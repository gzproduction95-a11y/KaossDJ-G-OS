"""Build and exercise an in-memory, maintenance-only MCU application. No device or VSB output."""
from hashlib import sha256
from itertools import product
from struct import iter_unpack, pack
from unittest.mock import patch

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_PRIMASK, UC_ARM_REG_R0, UC_ARM_REG_SP

from build_spi_diagnostic import SETUP_HOOK, USB_CONFIG, diagnostic_layout, standalone_chord
from check_dsp_mix import DUMP, DUMP_SHA
from check_early_spi_boot import KEY_SCAN, SERVICE_FLAG, STACK, trace_start
from check_ep0 import ControlPipe, enumerate_device, request
from check_integrated import BOOT_PINS, USB_RESET, StartupPipe, test_update_entry
from check_recording import HERE, VSB_SHA, assemble, read
from check_recovery_readback import EXPECTED_ID, KDJ3, KDJ3_SHA, SECTOR, SIZE
from firmware_layout import APP_ADDRESS, APP_END, thumb_branch
from read_spi_diagnostic import read_block, read_identity
from recovery_resident_data import INSTALL_BANKS, MASTER_INSTALL_BANKS, REFERENCE_BANKS, compress_reference

REFERENCE, WORKER, PROBE, EP0, PUMP, GUARD = 0x6000, 0x7020, 0x74a0, 0x75c0, 0x7700, 0x77c0
RESIDENT_EP0, RESIDENT_PUMP = 0xf520,0x7750
INSTALL_PUMP, INSTALL_GUARD = 0x7820,0x7880
STATE, SCRATCH = 0x20002b4c, 0x20002c4c
IDLE = GUARD + 0x18
KEY_RESULT = 0x944c
PUMP_HOOK = 0xeb22
SERVICE_SHA = "8ce51043a715f29b629324db4f5a0356f94966b22312c87ee992c9b378c3633f"


def build_profile(worker_bytes=b"", pump_bytes=b"", *, fixed_recording=None, three=False,
                  resident=False, resident_target=None, master=False):
    assert not (three and resident)
    installing = resident_target is not None
    assert resident or not (installing or master)
    multi = three or resident
    ep0_address,pump_address = (RESIDENT_EP0,RESIDENT_PUMP) if resident else (EP0,PUMP)
    guard_address = GUARD
    if installing:
        pump_address,guard_address = INSTALL_PUMP,INSTALL_GUARD
    stock = (HERE.parent / "official" / "KaossDJ_v0106.vsb").read_bytes()
    baseline = (HERE / KDJ3).read_bytes()
    backup = DUMP.read_bytes()
    assert sha256(stock).hexdigest() == VSB_SHA and sha256(baseline).hexdigest() == KDJ3_SHA
    assert sha256(backup).hexdigest() == DUMP_SHA and sha256(backup[SECTOR:SECTOR+SIZE]).hexdigest() == SERVICE_SHA
    reference, probe_address, options = backup, PROBE, ()
    if multi:
        assert fixed_recording is None and worker_bytes and pump_bytes
        probe_address, options = 0x5f10, ("RECOVERY_THREE",)
        if resident:
            options += ("RECOVERY_RESIDENT",)
        if master:
            options += ("RECOVERY_MASTER",)
        if installing:
            options += ("RESIDENT_INSTALL",)
    if fixed_recording is not None:
        if sha256(fixed_recording).hexdigest() != "6afb2b1a7918235be156a0e9d1766ebf90d64721444b381b2e0587f2b007ce62":
            raise ValueError("只接受已固定校验的单扇区录音布局")
        assert fixed_recording[:SECTOR] == backup[:SECTOR] and fixed_recording[SECTOR+SIZE:] == backup[SECTOR+SIZE:]
        reference, probe_address, options = fixed_recording, PROBE + 0x40, ("FIXED_RECORDING_INSTALL",)
    image = bytearray(baseline[256:])
    assert len(image) == APP_END - APP_ADDRESS
    def install(start, blob, limit):
        assert APP_ADDRESS <= start <= start + len(blob) <= limit <= APP_END
        image[start-APP_ADDRESS:start-APP_ADDRESS+len(blob)] = blob
    (previous, _), *_ = diagnostic_layout(stock[256:], standalone=True, registers=True, early_keys=True)
    assert image[SETUP_HOOK-APP_ADDRESS:SETUP_HOOK-APP_ADDRESS+4] == thumb_branch(SETUP_HOOK, previous)
    assert image[KEY_RESULT-APP_ADDRESS:KEY_RESULT-APP_ADDRESS+4] == bytes.fromhex("b7 49 08 70")
    install(REFERENCE, reference[SECTOR-16:SECTOR+SIZE+16], WORKER)
    install(WORKER, bytes.fromhex("00 de") * ((0x7800-WORKER)//2), 0x7800)
    if three:
        install(0x7800, backup[0x74000-16:0x75000+16], 0x8820)
        extra = backup[0x7f000-16:0x80000+16]
        install(0x5100,extra[:0xe10],probe_address)
        install(0xf300,extra[0xe10:],0xf510)
    if resident:
        packed, used = (compress_reference(resident_target,install_from=backup,master=master)
                        if installing else compress_reference(backup,master=master))
        offset = 0
        banks = (MASTER_INSTALL_BANKS if master else INSTALL_BANKS) if installing else REFERENCE_BANKS
        for start,end in banks:
            n = end-start
            install(start,packed[offset:offset+n],end)
            offset += n
        assert offset == len(packed)
        print(f"Fixed references use {used} of {offset} reserved bytes.")
    install(WORKER, worker_bytes, pump_address if resident else EP0 if multi else probe_address)
    shared = (f"RECOVERY_STATE={STATE:#x}", f"RECOVERY_SCRATCH={SCRATCH:#x}")
    install(probe_address, assemble("recovery_probe_ep0.S", shared), REFERENCE if multi else EP0)
    handler = assemble("recovery_control_ep0.S", (*shared, *options, f"RECOVERY_PROBE={probe_address | 1:#x}",
                       f"RECOVERY_NEXT={previous | 1:#x}"))
    install(ep0_address,handler,0xf660 if resident else PUMP)
    if pump_bytes:
        assert worker_bytes
        # KDJ3 has already configured the USB pins. Replace MOVW r3,#0x9319
        # before the call enables USB interrupts; the foreground pump owns init.
        assert image[PUMP_HOOK-APP_ADDRESS:PUMP_HOOK-APP_ADDRESS+8] == bytes.fromhex("49 f2 19 33 98 47 30 bf")
        install(pump_address,pump_bytes,guard_address)
        install(PUMP_HOOK, thumb_branch(PUMP_HOOK,pump_address), PUMP_HOOK+4)
    guard = assemble("recovery_profile_keys.S")
    assert guard[IDLE-GUARD:IDLE-GUARD+2] == bytes.fromhex("30 bf")
    install(guard_address,guard,0x7900 if installing else 0x7800)
    install(KEY_RESULT, thumb_branch(KEY_RESULT,guard_address), KEY_RESULT+4)
    install(SETUP_HOOK, thumb_branch(SETUP_HOOK,ep0_address), SETUP_HOOK+4)
    image[14:16] = bytes(2)
    checksum = sum(word for (word,) in iter_unpack("<H", image))
    image[14:16] = pack("<H", -checksum & 0xffff)
    assert sum(word for (word,) in iter_unpack("<H", image)) & 0xffff == 0
    return bytes(image)


def reject_reference_reads(cpu, kind, address, size, value, _):
    raise AssertionError(f"Unexpected access to the immutable reference at {address:#x}")


def check_cold_entry(image, *, extra_reference_spans=(), preserved_sram=()):
    """Execute the archived application entry before the key scanner. ROM peripherals are modeled."""
    pipe = ControlPipe(image)
    cpu = pipe.cpu
    rom = 0x01000000
    cpu.mem_map(rom, 0x2000)
    cpu.mem_map(0xe000e000, 0x1000)
    # No bootloader dump. Model an already active SRAM vector table supplied by the IPL.
    cpu.mem_write(0xe000ed08, pack("<I", 0x20000000))
    for address,data in preserved_sram:
        cpu.mem_write(address,data)
    tables = {0x78: (0, 0x10), 0x44: (0x18, 0x5c, 0x60), 0x38: (4, 0x14),
              0x3c: (0, 4, 0x0c, 0x38, 0x4c), 0x48: (0, 0x18)}
    for n, (slot, offsets) in enumerate(tables.items(), 1):
        table = rom + 0x100*n
        cpu.mem_write(rom+slot, pack("<I", table))
        for offset in offsets:
            fn = rom + 0x1000 + n*0x100 + offset
            cpu.mem_write(table+offset, pack("<I", fn | 1))
            cpu.mem_write(fn, bytes.fromhex("70 47"))
            if (slot, offset) == (0x44, 0x60):
                cpu.hook_add(UC_HOOK_CODE, lambda dev, *_: dev.reg_write(UC_ARM_REG_R0, 80_000_000),
                             begin=fn, end=fn)
    def forbid(_cpu, address, size, _):
        raise AssertionError(f"Early application executed replaced audio code at {address:#x}")
    cpu.hook_add(UC_HOOK_CODE, forbid, begin=REFERENCE, end=0x77ff)
    cpu.hook_add(UC_HOOK_MEM_READ, reject_reference_reads, begin=REFERENCE, end=0x77ff)
    for begin,end in extra_reference_spans:
        cpu.hook_add(UC_HOOK_CODE, forbid, begin=begin, end=end-1)
        cpu.hook_add(UC_HOOK_MEM_READ, reject_reference_reads, begin=begin, end=end-1)
    entry = int.from_bytes(image[:4], "little")
    assert entry == 0xdee1
    cpu.emu_start(entry, 0xc9a0, count=500_000)
    assert cpu.reg_read(UC_ARM_REG_PC) == 0xc9a0
    for address,data in preserved_sram:
        assert read(cpu,address,len(data)) == data, hex(address)
    assert read(cpu, STATE, 24) == bytes(24)
    assert 0x20005000 < cpu.reg_read(UC_ARM_REG_SP) <= 0x20006000
    assert read(cpu, 0x20000000 + 0x25*4, 4) == pack("<I", 0xcd0b)
    # The factory starts this display timer before scanning the keys. Dispatch
    # the installed handler through a full LED scan, including its rollover.
    cpu.mem_map(0x40025000, 0x2000)
    def reject_audio_ring(_cpu, kind, address, size, value, _):
        raise AssertionError(f"Pre-service timer touched the recovery state/ring at {address:#x}")
    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, reject_audio_ring, begin=STATE, end=0x20003b4b)
    for _ in range(64):
        pipe.service(0xcd0a)
    assert read(cpu, 0x20004364, 4) == pack("<I", 64)
    print("Application entry, SRAM init and 64 factory display timer IRQs avoided the maintenance overlay.")


def check_boot_routing(stock, image, boot, *, extra_reference_spans=(), guard_address=GUARD):
    # The original classifier consumes only these five keys. Add each other
    # enabled physical key to the masks to cover inexact chord rejection.
    pipe = ControlPipe(image)
    cpu = pipe.cpu
    masks = {}
    for logical in (0x2b, 0x5a, 0x17, 0x18, 0x1b):
        cpu.reg_write(UC_ARM_REG_R0, logical)
        pipe.service(0x9f32)
        masks[logical] = cpu.reg_read(UC_ARM_REG_R0)
    ab = masks[0x2b] | masks[0x5a]
    assert ab == standalone_chord(stock)
    ipl = ab | masks[0x1b]
    cpu.mem_write(KEY_SCAN, bytes([255])*4)
    pipe.service(0x9f50)
    extra_mask = cpu.reg_read(UC_ARM_REG_R0) & ~sum(masks.values())
    extras = [1 << i for i in range(32) if extra_mask & (1 << i)] + [0, extra_mask]
    cases = 0
    def forbid(_cpu, address, size, _context):
        raise AssertionError(f"Key path entered recovery data or worker at {address:#x}")
    cpu.hook_add(UC_HOOK_CODE, forbid, begin=REFERENCE, end=guard_address-1)
    cpu.hook_add(UC_HOOK_MEM_READ, reject_reference_reads, begin=REFERENCE, end=WORKER-1)
    for begin,end in extra_reference_spans:
        cpu.hook_add(UC_HOOK_CODE,forbid,begin=begin,end=end-1)
        cpu.hook_add(UC_HOOK_MEM_READ,reject_reference_reads,begin=begin,end=end-1)
    idle = guard_address+(IDLE-GUARD)
    for mask_bits in product((0, 1), repeat=5):
        base = sum(value * bit for value, bit in zip(masks.values(), mask_bits))
        for extra, mode in product(extras, (0, 1)):
            keys = base | extra
            service = keys == ab and mode == 0
            end = boot if service else (0xc9be if keys == ipl else idle)
            cpu.mem_write(KEY_SCAN, pack("<I", keys))
            cpu.mem_write(BOOT_PINS, pack("<I", mode << 3))
            cpu.mem_write(SERVICE_FLAG, bytes(1))
            cpu.reg_write(UC_ARM_REG_SP, STACK)
            cpu.reg_write(UC_ARM_REG_PRIMASK, 0)
            cpu.emu_start(0xc9b7, end, count=1000)
            assert cpu.reg_read(UC_ARM_REG_PC) == end and cpu.reg_read(UC_ARM_REG_SP) == STACK
            assert read(cpu, SERVICE_FLAG, 1) == bytes([0x53 if service else (1 if keys == ipl else 0x54)])
            assert cpu.reg_read(UC_ARM_REG_PRIMASK) == int(end == idle)
            cases += 1
    print(f"{cases} key/switch combinations: exact service or IPL, otherwise parked with IRQs masked.")


def check():
    stock = (HERE.parent / "official" / "KaossDJ_v0106.vsb").read_bytes()[256:]
    expected = DUMP.read_bytes()
    image = build_profile()
    _, (boot, code), *_ = diagnostic_layout(stock, standalone=True, registers=True, early_keys=True)
    wait = boot + code.index(bytes.fromhex("30 bf"))
    assert image[REFERENCE-APP_ADDRESS:WORKER-APP_ADDRESS] == expected[SECTOR-16:SECTOR+SIZE+16]
    check_cold_entry(image)
    check_boot_routing(stock, image, boot)
    test_update_entry(stock, image)

    def audited_pipe(data):
        pipe = StartupPipe(data)
        cpu = pipe.cpu
        def forbid(_cpu, addr, size, _):
            raise AssertionError(f"Read-only service executed the reference or worker at {addr:#x}")
        cpu.hook_add(UC_HOOK_CODE, forbid, begin=REFERENCE, end=EP0-1)
        cpu.hook_add(UC_HOOK_MEM_READ, reject_reference_reads, begin=REFERENCE, end=WORKER-1)
        ControlPipe.service(pipe, 0xd944, instruction_limit=500_000)
        assert read(cpu, STATE, 16) == bytes(16)
        return pipe
    with patch("check_early_spi_boot.StartupPipe", audited_pipe):
        pipe, _, _, _, commands = trace_start(image, standalone_chord(stock), False, wait,
                                              flash_image=expected, identity=EXPECTED_ID)
    pipe.interrupt(bus_status=USB_RESET)
    enumerate_device(pipe, USB_CONFIG)
    def control(*args, **options):
        return pipe.transfer(request(*args, **options))
    assert read_identity(control) == (b"KDJ3", EXPECTED_ID)
    for _ in range(2):
        result = b"".join(read_block(control, pos, min(60, SECTOR + SIZE + 16 - pos))
                          for pos in range(SECTOR-16, SECTOR+SIZE+16, 60))
        assert result == expected[SECTOR-16:SECTOR+SIZE+16]
    # This layout test only enqueues a start request. It never executes a worker.
    assert control(0xc0, 0xd7, length=16) == pack("<4sIII", b"KDR1", 1, SECTOR, SIZE)
    assert control(0xc0, 0xd9, length=16) == bytes(16)
    assert control(0x40, 0xd8) == b""
    assert control(0xc0, 0xd9, length=16) == pack("<4I", 1, 0, 0, 0)
    assert {packet[0] for packet in commands} == {0x03, 0x9f}
    print("Fixed restore data, original IPL request, maintenance EP0 and two readbacks matched. No VSB emitted.")


if __name__ == "__main__":
    check()
