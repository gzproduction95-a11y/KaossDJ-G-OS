"""Build and test the MCU Master startup layout inside the normal IPL application range."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from struct import iter_unpack, pack, pack_into, unpack_from
from zipfile import ZipFile
from zlib import crc32

from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

from check_ep0 import ControlPipe
from check_integrated import (StartupPipe, controller_packets, finish_usb_startup, start_usb,
                              test_control_table as check_control_table)
from check_master_gain_bridge import PROFILE
from check_master_stage_loader import STAGE_SECTOR, add_stage
from check_recording import GAIN, INPUT, OUTPUT, STATE, assemble, call, fixture, read
from check_spi_read import install_spi
from check_usb_timing import prepare_capture
from firmware_layout import (APP_ADDRESS, APP_END, CAPTURE_STEREO_SETUP, DELTA, FLASH_CALLBACK,
                             STANDALONE_CONTROL_TAIL, USB_CODE, USB_PROFILE, build_application,
                             table_delta, thumb_branch)

ROOT = Path(__file__).resolve().parents[1]
BOOT_SHA = "cb4dc5bc17fd99c09ddd06ebe5d190160cee07ad9fdb3e306a804c7bd2ed6b00"
STOCK = ROOT / "official/KaossDJ_v0106.vsb"
CONTEXT, READY, STAGE_BASE, STACK_BASE = 0x20004a00, 0x20004a40, 0x20004a44, 0x20005000
BOOT_PINS = 0x20002b28
SPI_INIT, IPL_SPI_INIT, LOADER, SSI_HELPERS = 0xd2c4, 0x35dc, 0xd2c8, 0xd34c
MODE_GETTER = 0xd778
LOCAL_GUARD, UART_GUARD, UART_CALL = 0xe9dc, 0xe9f4, 0xb988
ENTRY_PAGE = 0xc800
SUPERVISED_BASE = CONTEXT + 0x5c
SUPERVISED_TEST_DELAY = 17
AUTO_DELAY = 65  # Protocol action, outside the range of actual offsets.
OPEN_EVENT = CONTEXT + 0x58
UART_POLL_CALL, UART_POLL_STOCK = 0xb998, 0xb97e


def read_boot(archive):
    with ZipFile(archive) as data:
        boot = data.read("mcu-boot.bin")
    assert len(boot) == APP_ADDRESS and sha256(boot).hexdigest() == BOOT_SHA
    return boot


def linked_resident_stage(delay=None, *, abort_ready=False, duplex=False):
    payload = bytearray()
    locations = {}
    defines = (f"SESSION_CONTEXT={CONTEXT:#x}",)
    stage_base = STAGE_BASE if delay is None else SUPERVISED_BASE
    sources = ("master_session_rx.S", "master_session_audio.S", "master_session_tx.S", "record_callback.S")
    if delay is not None:
        if type(delay) is not int or not 0 <= delay <= AUTO_DELAY:
            raise ValueError("Expected a fixed delay or the automatic calibration action")
        sources += ("master_session_foreground.S",)
    assert not duplex or delay == AUTO_DELAY
    for name in sources:
        address = stage_base + len(payload)
        locations[name] = address
        if name == "record_callback.S":
            audio = locations["master_session_audio.S"]
            args = ("FIXED_CAPTURE_LEVEL", "CAPTURE_BEFORE_GAIN", f"MASTER_RESIDENT_ENQUEUE={audio+(0xa1 if delay==AUTO_DELAY else 0xe1):#x}",
                    f"MASTER_RESIDENT_LOCAL={(0x11112223 if duplex else audio+1):#x}")
        elif name == "master_session_foreground.S":
            args = (*defines, f"MASTER_DELAY={delay}", f"MASTER_LOCAL_GUARD={LOCAL_GUARD|1:#x}",
                    f"MASTER_SESSION_TX={locations['master_session_tx.S']|1:#x}")
            if duplex:
                args += ("MASTER_DUPLEX", "DUPLEX_SERVICE=0x11112225")
        elif name in ("master_session_tx.S", "master_session_audio.S") and delay is not None:
            args = (*defines, "MASTER_SUPERVISED")
            if delay == AUTO_DELAY:
                args += ("MASTER_AUTOCAL",)
        else:
            args = defines
        if abort_ready and name in ('master_session_rx.S','master_session_audio.S','master_session_foreground.S'):
            args += ("MASTER_ABORT_READY",)
        payload += assemble(name, args)
        payload += bytes(-len(payload) % 4)
    assert stage_base+len(payload) <= STACK_BASE + (0x40 if duplex else 0)
    return bytes(payload), locations


def build_resident(stock, boot, *, delay=None, abort_ready=False, prepared=None):
    payload, locations = prepared or linked_resident_stage(delay,abort_ready=abort_ready)
    if delay == AUTO_DELAY:
        assert boot[0x4c48:0x4c88] == bytes(64)
    app = bytearray(build_application(stock, **PROFILE, master_gain_bridge=True))

    def put(address, data, last):
        assert APP_ADDRESS <= address < address+len(data) <= last <= APP_END, (hex(address), len(data))
        at = address-APP_ADDRESS
        app[at:at+len(data)] = data

    # The board's immutable IPL configures the very same SSI3 clock, pins
    # and chip select. Keep the application entry at D2C4 for factory callers.
    assert boot[0x3700:0x371c] == stock[0xd3a4-APP_ADDRESS:0xd3c0-APP_ADDRESS]
    put(SPI_INIT, thumb_branch(SPI_INIT, IPL_SPI_INIT), LOADER)
    stage_base = STAGE_BASE if delay is None else SUPERVISED_BASE
    params = {"SOURCE": STAGE_SECTOR, "BASE": stage_base, "LENGTH": len(payload), "CRC": crc32(payload), "READY": READY}
    loader = assemble("master_stage_loader.S", ("MASTER_STAGE_SINGLE_READ", *(
        f"MASTER_STAGE_{name}={n:#x}" for name, n in params.items())))
    put(LOADER, loader, SSI_HELPERS)

    boot_defines = (f"SESSION_CONTEXT={CONTEXT:#x}", f"MASTER_STAGE_READY={READY:#x}", f"MASTER_LOADER={LOADER+1:#x}")
    if delay is not None:
        boot_defines += (f"MASTER_STAGE_POLL={locations['master_session_foreground.S']|1:#x}",)
    assert FLASH_CALLBACK == 0xff88
    assert stock[0x8778:0x8782] == bytes.fromhex("10480068c0f3c0007047")
    cold = bytearray(assemble("master_resident_boot.S", boot_defines))
    if delay is not None:
        guard_offset = 0x64
        assert cold[0x50:0x54] == pack("<I", READY)
        assert cold[0x70:0x74] == bytes(4)
        cold[0x70:0x74] = thumb_branch(FLASH_CALLBACK+0x70, UART_POLL_STOCK)
        at = UART_POLL_CALL-APP_ADDRESS
        assert stock[at:at+4] == thumb_branch(UART_POLL_CALL, UART_POLL_STOCK, link=True)
        put(UART_POLL_CALL, thumb_branch(UART_POLL_CALL, FLASH_CALLBACK+guard_offset, link=True), UART_POLL_CALL+4)
        ep0 = assemble("integration_ep0.S", ("CAPTURE_48KHZ", f"USB_CODE_ADDRESS={USB_CODE:#x}",
            f"CAPTURE_PROFILE_ADDRESS={USB_PROFILE:#x}", f"MASTER_USB_OPEN={OPEN_EVENT:#x}"))
        put(USB_CODE, ep0, USB_PROFILE)
    put(FLASH_CALLBACK, cold, APP_END)
    put(MODE_GETTER, thumb_branch(MODE_GETTER, FLASH_CALLBACK), MODE_GETTER+4)

    assert DELTA + len(table_delta(stock, compact_xor=True)) == LOCAL_GUARD
    guards = assemble("master_resident_guards.S", (f"MASTER_STAGE_READY={READY:#x}",
                      f"MASTER_STAGE_CALLBACK={locations['record_callback.S']+1:#x}",
                      f"MASTER_STAGE_UART={locations['master_session_rx.S']+1:#x}"))
    put(LOCAL_GUARD, guards, 0xea0c)
    assert stock[UART_CALL-APP_ADDRESS:UART_CALL-APP_ADDRESS+4] == thumb_branch(UART_CALL, 0xb6b8, link=True)
    put(UART_CALL, thumb_branch(UART_CALL, UART_GUARD, link=True), UART_CALL+4)
    put(0x86bc, pack("<I", LOCAL_GUARD | 1), 0x86c0)

    for address, size in ((CAPTURE_STEREO_SETUP, 6), (STANDALONE_CONTROL_TAIL, 4)):
        at = address-APP_ADDRESS
        put(address, stock[at:at+size], address+size)
    pack_into("<H", app, 14, 0)
    pack_into("<H", app, 14, -sum(word for word, in iter_unpack("<H", app)) & 0xffff)
    start = ENTRY_PAGE-APP_ADDRESS
    assert app[start:start+1024] == stock[start:start+1024]
    return bytes(app), payload, (len(loader), len(cold), len(guards))


def stage_peripherals(cpu, boot, external, pb3, *, usb_startup=False):
    if not any(lo == 0 for lo,hi,perms in cpu.mem_regions()):
        cpu.mem_map(0, APP_ADDRESS)
    cpu.mem_write(0, boot)

    def board_gpio(port, mask, value):
        if (port, mask) == (0x40005000, 8):
            pb3.append(value)
            return True
        return False

    return install_spi(cpu, flash=external, board_gpio=board_gpio, usb_startup=usb_startup)[1]


def cold_start(stock, boot, app, external, payload, *, controller, valid, stage_base):
    cpu = fixture(app, None)
    pb3 = []
    trace = stage_peripherals(cpu, boot, external, pb3)
    cpu.mem_write(CONTEXT, b"\xa5" * (STACK_BASE-CONTEXT))
    cpu.mem_write(BOOT_PINS, bytes((8 if controller else 0,)))
    cpu.reg_write(UC_ARM_REG_SP, 0x20005ff8)
    # Start on the unmodified BL used before the native USB setup and the
    # later PJ2 release. Both the original call and the guarded loader run.
    cpu.emu_start(0xca05, 0xca08, count=260_000)
    assert (cpu.reg_read(UC_ARM_REG_PC), cpu.reg_read(UC_ARM_REG_R0)) == (0xca08, 1)
    assert cpu.reg_read(UC_ARM_REG_SP) == 0x20005ff8
    if controller:
        assert not trace and not pb3
        assert read(cpu, READY, 4) == bytes(4)
        assert read(cpu, stage_base, len(payload)) == b"\xa5" * len(payload)
    else:
        assert pb3 == [0, 8]
        assert read(cpu, CONTEXT, 60) == bytes(60)
        assert read(cpu, READY, 4) == pack("<I", valid)
        assert trace == [b"\x03" + STAGE_SECTOR.to_bytes(3, "big") + bytes(len(payload))]
        expected = payload if valid else bytes(len(payload))
        assert read(cpu, stage_base, len(payload)) == expected

    pcm = pack("<16i", *(0x178000 * i - 0x9a0000 for i in range(16)))
    baseline = fixture(stock, None)
    for target in (cpu, baseline):
        target.mem_write(INPUT, pcm)
        target.mem_write(GAIN+2, pack("<hh", -8193, 16001))
    call(baseline, 0x8100)
    if not controller:
        call(cpu, LOCAL_GUARD)
        assert read(cpu, OUTPUT, 64) == read(baseline, OUTPUT, 64)


def power_only(stock, boot, app, external, payload, *, stage_base):
    baseline = StartupPipe(stock)
    start_usb(baseline, controller=False, expected=False)
    pipe = StartupPipe(app)
    pb3, transactions = [], []

    def prepare(cpu):
        transactions.append(stage_peripherals(cpu, boot, external, pb3, usb_startup=True))

    start_usb(pipe, controller=False, expected=True, setup_peripherals=prepare)
    finish_usb_startup(pipe, host_configured=False)
    assert pb3 == [0, 8] and len(transactions[0]) == 1
    assert read(pipe.cpu, READY, 4) == pack("<I", 1)
    assert read(pipe.cpu, stage_base, len(payload)) == payload
    assert read(pipe.cpu, CONTEXT, 60) == bytes(60), "No USB host must not start or hold a recording session"
    for block in range(4):
        pcm = pack("<16i", *((i+block)*0x140000 - 0x980000 for i in range(16)))
        gains = pack("<hh", 1000*(block+1), -7000+block)
        for device in (baseline, pipe):
            device.cpu.mem_write(INPUT, pcm)
            device.cpu.mem_write(GAIN+2, gains)
        baseline.service(0x8100)
        pipe.service(LOCAL_GUARD)
        assert read(pipe.cpu, OUTPUT, 64) == read(baseline.cpu, OUTPUT, 64)
    assert read(pipe.cpu, CONTEXT, 60) == bytes(60)
    print("Power-only boot: USB wait expired, no recording session started, and local A/B matched stock.")


def test(archive, dsp_flash, *, delay=None, combined=None, abort_ready=False):
    stock = STOCK.read_bytes()[256:]
    boot = read_boot(archive)
    app, payload, lengths = build_resident(stock, boot, delay=delay,abort_ready=abort_ready)
    if combined is not None:
        app = combined
    base = STAGE_BASE if delay is None else SUPERVISED_BASE
    external = add_stage(dsp_flash, payload)
    pipe = ControlPipe(app,boot=boot)
    # The native C copy/clear tables may not touch the resident reservation.
    probe = bytes(range(256))*7
    pipe.cpu.mem_write(CONTEXT, probe)
    pipe.service(0xd944, instruction_limit=500_000)
    assert read(pipe.cpu, CONTEXT, len(probe)) == probe
    assert not any(CONTEXT <= word < STACK_BASE for word, in iter_unpack("<I", stock))
    cold_start(stock, boot, app, external, payload, controller=False, valid=True, stage_base=base)
    cold_start(stock, boot, app, dsp_flash, payload, controller=False, valid=False, stage_base=base)
    corrupt = bytearray(external)
    corrupt[STAGE_SECTOR+32] ^= 1
    cold_start(stock, boot, app, bytes(corrupt), payload, controller=False, valid=False, stage_base=base)
    cold_start(stock, boot, app, external, payload, controller=True, valid=False, stage_base=base)
    power_only(stock, boot, app, external, payload, stage_base=base)
    check_control_table(stock, app)
    old, new = (prepare_capture(stock, firmware, controller=True,boot=boot) for firmware in (stock, app))
    assert controller_packets(old) == controller_packets(new)
    print(f"Resident code {len(payload)} bytes; IPL app flash additions cover {lengths} bytes of loader, boot and guards.")
    print("Cold Standalone loaded through stock SPI before PJ2; absent/corrupt payload kept native local audio.")
    print("Controller issued no SPI transfer and retained identical packets. Its IPL entry page is byte-identical.")
    return app, external


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("preflight", type=Path)
    args = parser.parse_args()
    flash = ROOT / "incoming/KAOSS-DJ_SPI_000000-0EFFFF_c22015.bin"
    test(args.preflight, flash.read_bytes())
