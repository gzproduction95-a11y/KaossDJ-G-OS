"""Exercise the fixed 4 KiB recovery worker with native MCU instructions and simulated SPI."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack
from subprocess import run
from tempfile import TemporaryDirectory

from unicorn import UcError
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0

from build_spi_diagnostic import USB_CONFIG, standalone_chord
from check_dsp_mix import DUMP, DUMP_SHA
from check_early_spi_boot import trace_start
from check_ep0 import ControlPipe, enumerate_device, request
from check_integrated import USB_RESET
from check_recording import HERE, VSB_SHA, assemble, read
from check_recovery_profile import REFERENCE as REF, WORKER, STATE, PUMP, build_profile
from check_recovery_readback import EXPECTED_ID, KDJ3, KDJ3_SHA, SECTOR, SIZE
from check_spi_read import install_spi
from offline_spi_nor import ERASE, PROGRAM, OfflineSectorNOR, SimulatedPowerLoss
from read_spi_diagnostic import read_block, read_identity
from recovery_session import OUTSIDE_SHA, outside_digest, recover_original

IDLE, STARTING, SCAN, ERASE_NEXT, ERASE_WAIT, BLANK_CHECK = range(6)
COPY, PROGRAM_WAIT, PAGE_CHECK, FINAL_CHECK, DONE, FAILED = range(6, 12)
PROTECTED, WRONG_ID, WRONG_BORDER = 4, 5, 6
SECTOR_SHA = "8ce51043a715f29b629324db4f5a0356f94966b22312c87ee992c9b378c3633f"


def compile_worker(*, recording_install=False, three=False, resident=False, resident_install=False, master=False):
    assert resident or not (resident_install or master)
    assert sum((three,resident,recording_install)) <= 1
    with TemporaryDirectory() as tmp:
        source = Path(tmp) / "worker.S"
        run(["clang", "--target=armv7em-none-eabi", "-mcpu=cortex-m4", "-mthumb", "-Oz",
             "-ffreestanding", "-fno-builtin", "-fno-jump-tables", "-Wall", "-Wextra", "-Werror",
             f"-DRECOVERY_STATE={STATE:#x}", f"-DRECOVERY_REFERENCE={REF:#x}",
             *(["-DFIXED_RECORDING_INSTALL"] if recording_install else []),
             *(["-DRECOVERY_THREE"] if three or resident else []),
             *(["-DRECOVERY_RESIDENT"] if resident else []),
             *(["-DRESIDENT_INSTALL"] if resident_install else []),
             *(["-DRECOVERY_MASTER"] if master else []),
             "-S", str(HERE / "stock_sector_restore.c"), "-o", str(source)], check=True)
        return assemble(source)


class Job:
    def __init__(self, pipe, *, now=0):
        self.pipe = pipe
        self.now = now

    def status(self):
        return unpack("<4I", read(self.pipe.cpu, STATE, 16))

    def tick(self):
        self.pipe.cpu.reg_write(UC_ARM_REG_R0, self.now)
        self.pipe.service(WORKER, instruction_limit=600_000)
        self.now = (self.now + 5) & 0xffffffff
        return self.status()

    def finish(self):
        for _ in range(850):
            _, phase, _, err = self.tick()
            if phase in (FAILED, DONE):
                return phase, err
        raise AssertionError("foreground worker did not terminate")


def worker_job(app, chip, *, request_flag=True, now=0):
    pipe = ControlPipe(app)
    install_spi(pipe.cpu, backend=chip)
    pipe.cpu.mem_write(0x20002400, b"\x53")
    pipe.cpu.mem_write(STATE,pack("<I",int(request_flag))+bytes(24))
    return Job(pipe, now=now)


def submitted(chip):
    return [p for p in chip.events if p[0] in (PROGRAM, ERASE)]


def variants(app, original, *, all_cuts):
    erased = bytearray(original)
    erased[SECTOR:SECTOR+SIZE] = b"\xff" * SIZE
    blocked_bits = bytearray(original)
    blocked_bits[SECTOR:SECTOR+SIZE] = bytes(SIZE)
    # Emulate one missing byte in any otherwise matching factory page.
    partial = bytearray(original)
    i = next(i for i in range(SECTOR, SECTOR+SIZE) if partial[i] != 255)
    partial[i] = 255
    for image, erases, pages in ((original, 0, 0), (partial, 1, 16), (erased, 1, 16), (blocked_bits, 1, 16)):
        chip = OfflineSectorNOR(image)
        job = worker_job(app, chip)
        assert job.finish() == (DONE, 0) and chip.data == original
        assert [p[0] for p in submitted(chip)] == [ERASE] * erases + [PROGRAM] * pages
        before = len(chip.events)
        job.tick()
        assert len(chip.events) == before
    print("Stock unchanged; any mismatch starts a fresh verified sector erase before the 16 factory pages.")

    # Validate actual command data and address at every mutation, independent
    # of the flash model's own bounds checking.
    mutations = submitted(chip)
    for page, packet in enumerate(mutations[1:]):
        pos = SECTOR + 256 * page
        assert packet == bytes([PROGRAM]) + pos.to_bytes(3, "big") + original[pos:pos+256]
    assert mutations[0] == bytes.fromhex("20 07 00 00")
    cuts = list(range(1, 18)) if all_cuts else [1, 2, 9, 17]
    for cut in cuts:
        chip = OfflineSectorNOR(blocked_bits, cut_at=cut)
        try:
            worker_job(app, chip).finish()
        except SimulatedPowerLoss:
            pass
        else:
            raise AssertionError(f"modeled power cut {cut} was not reached")
        resumed = OfflineSectorNOR(chip.data)
        assert worker_job(app, resumed).finish() == (DONE, 0) and resumed.data == original
        assert outside_digest(chip.data) == outside_digest(resumed.data) == OUTSIDE_SHA
    print(f"{len(cuts)} interrupted commands resumed from fresh MCU state; whole 983040-byte backup matched.")
    for options, phase, code, writes in (({"protected": True}, FAILED, PROTECTED, 0),
                                        ({"identity": b"\xef\x40\x14"}, FAILED, WRONG_ID, 0),
                                        ({"silent_at": 1}, FAILED, 8, 1),
                                        ({"silent_at": 2}, FAILED, 9, 2),
                                        ({"stuck_busy": True}, FAILED, 3, 1)):
        chip = OfflineSectorNOR(blocked_bits, **options)
        assert worker_job(app, chip, now=0xffffff00).finish() == (phase, code)
        assert len(submitted(chip)) == writes
    guard = blocked_bits.copy()
    guard[SECTOR-1] ^= 0x80
    chip = OfflineSectorNOR(guard)
    assert worker_job(app, chip).finish() == (FAILED, WRONG_BORDER) and not submitted(chip)
    for state_change, expected in ((("mode", 8), 1), (("page", 16), 10), (("reference", 0), 2)):
        chip = OfflineSectorNOR(partial)
        job = worker_job(app, chip)
        kind, value = state_change
        if kind == "mode":
            job.pipe.cpu.mem_write(0x20002b28, bytes([value]))
        elif kind == "page":
            job.pipe.cpu.mem_write(STATE+4, pack("<2I", COPY, value))
        else:
            job.pipe.cpu.mem_write(REF, bytes([value]))
        assert job.finish() == (FAILED, expected) and not submitted(chip)
    print("Protection, wrong identity/reference/neighbor/mode/page, busy timeout and silent failures rejected.")


def connect_service(vsb, app, pump, chip, *, state_bytes=24, pump_address=PUMP):
    """Boot one fresh simulated MCU and enumerate its real control endpoint."""
    delays = []
    pipe, levels, _, _, tx = trace_start(app, standalone_chord(vsb[256:]), False, pump_address,
                                         stuck_clocks={(0x40004000,8):0, (0x40027000,32):1},
                                         backend=chip, recovery_delays=delays)
    assert levels == [0]
    cpu = pipe.cpu
    # The original audio queues lived in this area. Seed stale nonzero data;
    # only the actual foreground entry may clear it before USB enumeration.
    cpu.mem_write(STATE, b"\xaa" * state_bytes)
    loop = pump_address + pump.index(bytes.fromhex("20 46 a8 47"))  # mov r0,r4; blx r5
    end_of_step = loop + 12  # short backward branch immediately after ADDS r4,#1
    assert pump[end_of_step-pump_address-2:end_of_step-pump_address] == bytes.fromhex("01 34")
    try:
        cpu.emu_start(pump_address | 1, loop, count=40_000)
    except UcError as error:
        raise RuntimeError(f"USB entry stopped at {cpu.reg_read(UC_ARM_REG_PC):#x}, "
                           f"return {cpu.reg_read(UC_ARM_REG_LR):#x}") from error
    assert cpu.reg_read(UC_ARM_REG_PC) == loop and read(cpu, STATE, state_bytes) == bytes(state_bytes)

    def interrupt_call(function, *args):
        # Isolate the modeled exception's registers from the actual service loop.
        saved = cpu.context_save()
        try:
            return function(*args)
        finally:
            cpu.context_restore(saved)

    def foreground_step():
        cpu.emu_start(loop | 1, end_of_step, count=600_000)
        assert cpu.reg_read(UC_ARM_REG_PC) == end_of_step
        cpu.emu_start(end_of_step | 1, 0, count=1)
        assert cpu.reg_read(UC_ARM_REG_PC) == loop, (hex(cpu.reg_read(UC_ARM_REG_PC)), hex(loop), pump.hex())
        return unpack("<4I", read(cpu, STATE, 16))

    interrupt_call(lambda: pipe.interrupt(bus_status=USB_RESET))
    interrupt_call(enumerate_device, pipe, USB_CONFIG)
    def usb(setup):
        return interrupt_call(pipe.transfer, setup)
    return usb, foreground_step, delays, tx


def check_usb(vsb, app, original, pump, *, full_host=False, power_cut=False, restart_image=None):
    if restart_image is None:
        source = bytearray(original)
        source[SECTOR:SECTOR+SIZE] = bytes(SIZE)
    else:
        source = bytearray(restart_image)
    chip = OfflineSectorNOR(source, cut_at=9 if power_cut else None)
    usb, foreground_step, delays, tx = connect_service(vsb, app, pump, chip)
    status_request = request(0xc0, 0xd9, length=16)
    start_request = request(0x40, 0xd8)
    assert usb(status_request) == bytes(16)
    assert foreground_step() == (0, IDLE, 0, 0) and not submitted(chip)
    def control(*args):
        return usb(request(*args))
    if full_host:
        progress_log = []
        def progress(pass_num, done, total):
            if done == total:
                progress_log.append(pass_num)
                print(f"Finished archive-sized native USB pass {len(progress_log)}", flush=True)
        # The effective clock here counts firmware delay intervals; it excludes
        # the host's simulated-USB instrumentation overhead.
        try:
            result = recover_original(control, original, wait=foreground_step, progress=progress,
                                      clock=lambda: len(delays) / 1000)
        except SimulatedPowerLoss:
            assert power_cut and progress_log == [1, 2] and len(submitted(chip)) == 9
            assert chip.data != original and outside_digest(chip.data) == OUTSIDE_SHA
            print("Power removed during page eight: partial flash retained, both CPU and host session discarded.")
            return check_usb(vsb, app, original, pump, full_host=True, restart_image=bytes(chip.data))
        assert not power_cut and result == "verified_original"
        assert progress_log == [1, 2, 1, 2] and chip.data == original
        ops = [p[0] for p in tx if p[0] in (ERASE, PROGRAM)]
        assert ops == [ERASE] + [PROGRAM]*16
        print("Host confirmed 983040 bytes twice before and twice after a native USB recovery.")
        return
    assert usb(start_request) == b"" and not submitted(chip)
    for i in range(200):
        current = foreground_step()
        if i == 25:
            assert usb(start_request) == b"" and usb(status_request) == pack("<4I", *current)
            before = len(tx)
            assert usb(request(0xc0, 0xa1, length=32)) is None and len(tx) == before
        assert usb(status_request) == pack("<4I", *current)
        if current[1] in (DONE, FAILED):
            break
    assert current[1] == DONE and chip.data == original and len(delays) == i + 2
    assert read_identity(control) == (b"KDJ3", EXPECTED_ID)
    image_part = b"".join(read_block(control, SECTOR+i, min(60, SIZE-i)) for i in range(0, SIZE, 60))
    assert sha256(image_part).hexdigest() == SECTOR_SHA
    assert [p[0] for p in tx if p[0] in (ERASE, PROGRAM)] == [ERASE] + [PROGRAM]*16
    print("Early A+B entry with failed clocks: simulated USB start, progress and 4096-byte original readback passed.")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--all-cuts", action="store_true")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--worker-only", action="store_true")
    scope.add_argument("--usb-only", action="store_true")
    parser.add_argument("--full-host", action="store_true", help="four archive-sized USB reads on the native model")
    parser.add_argument("--power-cycle-host", action="store_true", help="also restart the full host session after a torn page")
    layout = parser.add_mutually_exclusive_group()
    layout.add_argument("--recording-layout", nargs=2, metavar=("BFIN_AS", "BFIN_OBJCOPY"),
                        help="start simulated USB recovery from the in-memory recording layout")
    layout.add_argument("--observer-layout", nargs=2, metavar=("BFIN_AS", "BFIN_OBJCOPY"),
                        help="start simulated USB recovery from the in-memory passive observer layout")
    args = parser.parse_args()
    stock = (HERE.parent / "official" / "KaossDJ_v0106.vsb").read_bytes()
    diag = (HERE / KDJ3).read_bytes()
    backup = DUMP.read_bytes()
    assert (sha256(stock).hexdigest(), sha256(diag).hexdigest(), sha256(backup).hexdigest()) == (VSB_SHA,KDJ3_SHA,DUMP_SHA)
    worker = compile_worker()
    pump = assemble("recovery_foreground.S", (f"RECOVERY_STATE={STATE:#x}", f"RECOVERY_WORKER={WORKER:#x}"))
    app = build_profile(worker, pump)
    print(f"{len(worker)} bytes of Thumb recovery code; immutable factory reference in simulated application.", flush=True)
    if not args.usb_only:
        variants(app, backup, all_cuts=args.all_cuts)
    if not args.worker_only:
        initial = None
        tools = args.recording_layout or args.observer_layout
        if tools:
            from check_dsp_master_runtime import recording_overlay
            from check_dsp_trace_resident import trial_image
            from check_dsp_trace_observer import assemble as assemble_dsp
            with TemporaryDirectory() as tmp:
                def compile_dsp(source):
                    return assemble_dsp(source, *tools, Path(tmp))
                if args.observer_layout:
                    initial = trial_image(backup, compile_dsp)
                else:
                    _, initial = recording_overlay(backup, compile_dsp)
            assert initial != backup and outside_digest(initial) == OUTSIDE_SHA
            print("Starting with the chosen single-sector DSP layout in simulated flash.", flush=True)
        check_usb(stock, app, backup, pump, full_host=args.full_host or args.power_cycle_host,
                  power_cut=args.power_cycle_host, restart_image=initial)
