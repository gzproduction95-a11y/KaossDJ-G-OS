"""Exercise the research VSB with the native USB and SSI3 code in Unicorn."""

import argparse
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_WRITE
from unicorn.arm_const import (
    UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R4,
    UC_ARM_REG_R5, UC_ARM_REG_R8, UC_ARM_REG_SP,
)

from build_spi_diagnostic import (
    CONFIG_HOOK, FLASH_TEST_HOOK, MODE_HOOK, SETUP_HOOK, STANDALONE_HOOKS, USB_BOOT, USB_CONFIG, USB_CONFIG_POINTER,
    build_spi_image, diagnostic_layout, standalone_chord,
)
from capture_profile import CONFIG_ADDRESS
from check_ep0 import ControlPipe, enumerate_device, request, test as test_stock_ep0
from check_integrated import (
    BOOT_PINS, GPIO_ROM, SOFT_CONNECT, SYSCTL, USB_INTERRUPT, USB_POWER, USB_RESET, USB_START, StartupPipe,
    board_ready, controller_packets, finish_usb_startup, read_sysctl_bit, start_usb, test_control_table,
    test_mode_callers, test_update_entry, write_sysctl_bit,
)
from check_recording import MODE, STATE, fixture, read, return_from_boundary
from check_spi_read import DATA_LIMIT, FACTORY_GPIO_EVENTS, IDENTITY, install_spi
from firmware_layout import APP_ADDRESS, TABLE_COPY, TABLE_END, TABLE_RELOCATED
from read_spi_diagnostic import (
    CHUNK_BYTES, REGISTER_REPLY_BYTES, REGISTERS, capture, read_diagnostic, read_identity, read_registers, save_new,
)


def boot_reader(pipe, waiting_address, *, keys=None):
    cpu = pipe.cpu
    cpu.mem_map(SYSCTL, 0x1000)
    cpu.mmio_map(0x43fc0000, 0x20000, read_sysctl_bit, None, write_sysctl_bit, None)
    cpu.mem_map(0xe000e000, 0x1000)
    cpu.mem_write(0xe000ed08, pack("<I", 0x20000000))
    cpu.mem_write(BOOT_PINS, pack("<I", 8 if keys is None else 0))
    if keys is not None:
        cpu.mem_write(0x20001ba8, pack("<I", keys))
    cpu.reg_write(UC_ARM_REG_R4, GPIO_ROM)
    cpu.reg_write(UC_ARM_REG_SP, 0x20005ff8)
    cpu.emu_start(USB_START | 1, waiting_address, count=20_000)
    assert cpu.reg_read(UC_ARM_REG_PC) == waiting_address
    assert pipe.registers[USB_POWER] & SOFT_CONNECT
    assert read(cpu, 0x200000f0, 4) == pack("<I", USB_INTERRUPT | 1)
    assert int.from_bytes(read(cpu, 0xe000e104, 4), "little") & (1 << 12)


def test_factory_fallback(application):
    cpu = fixture(application, None)
    cpu.mem_write(0x20002400, b"\x7f")  # Factory flash-test mode.
    cpu.reg_write(UC_ARM_REG_R5, 0x20002400)
    cpu.emu_start(FLASH_TEST_HOOK | 1, 0x9676, count=20)
    assert cpu.reg_read(UC_ARM_REG_PC) == 0x9676
    assert cpu.reg_read(UC_ARM_REG_R8) == 0x20002420


def model_clock_checks(cpu, events, *, passes, forbid_spi_writes=True):
    checks = {(0x40004000, 8, 0x1c5): "PA3 frame check",
              (0x40027000, 0x20, 0x1a0): "PH5 frame check"}

    def frame_check(cpu, address, size, _context):
        args = tuple(cpu.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
        events.append(checks[args])
        cpu.reg_write(UC_ARM_REG_R0, int(passes))
        return_from_boundary(cpu, address, size, None)

    def reject_flash_write(cpu, address, _size, _context):
        raise AssertionError(f"Entered factory SPI write routine {address:#x}")

    cpu.hook_add(UC_HOOK_CODE, frame_check, begin=0x9516, end=0x9516)
    if forbid_spi_writes:
        for address in (0xd83c, 0xd84e):
            cpu.hook_add(UC_HOOK_CODE, reject_flash_write, begin=address, end=address)


def test_controller_support(stock, application, keys, *, ipl=None):
    offset = CONFIG_ADDRESS - APP_ADDRESS
    length = int.from_bytes(stock[offset + 2:offset + 4], "little")
    profile = stock[offset:offset + length]
    packets = []
    for firmware in (stock, application):
        controller = StartupPipe(firmware,boot=ipl)
        controller.cpu.mem_write(0x20001ba8, pack("<I", keys))
        start_usb(controller, controller=True, expected=True)
        assert read(controller.cpu, 0x20002400, 1) == b"\0"
        controller.interrupt(bus_status=USB_RESET)
        enumerate_device(controller, profile)
        finish_usb_startup(controller, host_configured=True)
        assert controller.transfer(request(0xc0, 0xa0, length=8)) is None
        assert controller.transfer(request(0xc0, 0xa0, length=REGISTER_REPLY_BYTES)) is None
        controller.cpu.mem_write(MODE, b"\1")
        board_ready(controller, 0)
        assert controller.transfer(request(1, 11, 1, 1)) == b""
        assert controller.transfer(request(1, 11, 1, 2)) == b""
        assert read(controller.cpu, STATE + 8, 2) == b"\1\1"
        packets.append(controller_packets(controller))
    assert packets[0] == packets[1]
    print("Controller startup with A+B, descriptors, stream controls and captured USB packets match stock.")


def model_registers(cpu):
    addresses = (
        0x4000b000, 0x4000b004, 0x4000b010, 0x40007400, 0x40007420,
        0x4000751c, 0x4000752c, 0x400073fc,
    )
    values = (0xc7, 2, 8, 0xc2, 0x0d, 0xcf, 0x1101, 0x82)
    accesses = []

    def watch_register(_cpu, access, address, size, _value, _data):
        assert access != UC_MEM_WRITE, f"Snapshot wrote to {address:#x}"
        assert size == 4 and address in addresses, hex(address)
        accesses.append(address)

    for base in (0x4000b000, 0x40007000):
        cpu.mem_map(base, 0x1000)
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, watch_register, begin=base, end=base + 0xfff)
    for address, value in zip(addresses, values):
        cpu.mem_write(address, pack("<I", value))
    return addresses, values, accesses


def test_register_reply(pipe, id_bytes):
    addresses, values, accesses = model_registers(pipe.cpu)
    snapshot = read_registers(lambda *args: pipe.transfer(request(*args)))
    assert snapshot["jedec_id"] == id_bytes.hex(" ")
    assert snapshot["registers"] == {name: f"0x{value:08x}" for name, value in zip(REGISTERS, values)}
    assert snapshot["mcu_checks"] == {
        "spi_enabled_master_no_loopback": True,
        "spi_mode_3_eight_bits": True,
        "spi_clock_divider": 8,
        "clock_and_data_pins_muxed_to_ssi3": True,
        "all_four_spi_pins_digital_enabled": True,
        "chip_select_is_output_and_idle_high": True,
        "spi_rx_high_when_idle": False,
    }
    assert accesses == list(addresses)


def test(stock_vsb, *, full=False, standalone=False, registers=False):
    stock = stock_vsb[256:]
    image = build_spi_image(stock_vsb, standalone=standalone, registers=registers)
    application = image[256:]
    assert image[:256] == stock_vsb[:256]
    changes = {address for address, (a, b) in enumerate(zip(stock, application), APP_ADDRESS) if a != b}
    expected_ranges = [(0x500e, 0x5010), (TABLE_COPY, TABLE_COPY + 10),
                       (SETUP_HOOK, SETUP_HOOK + 4), (TABLE_RELOCATED, TABLE_END)]
    if standalone:
        expected_ranges.extend(((MODE_HOOK, MODE_HOOK + 4), (CONFIG_HOOK, CONFIG_HOOK + 4),
                                (FLASH_TEST_HOOK, FLASH_TEST_HOOK + 4),
                                (STANDALONE_HOOKS, 0x10000)))
    else:
        expected_ranges.extend(((USB_BOOT, USB_BOOT + 4), (USB_CONFIG_POINTER, USB_CONFIG_POINTER + 4)))
    for left, right in expected_ranges:
        assert changes.intersection(range(left, right))
        changes.difference_update(range(left, right))
    assert not changes
    test_update_entry(stock, application)
    test_control_table(stock, application)
    start_usb(StartupPipe(application), controller=False, expected=False)
    print("Standalone without the chord bypasses the diagnostic startup.")

    keys = standalone_chord(stock) if standalone else None
    if standalone:
        test_mode_callers(stock, application)
        test_factory_fallback(application)
        test_controller_support(stock, application, keys)
        test_stock_ep0(application, candidate=False)

    pipe = ControlPipe(application)
    hello = request(0xc0, 0xa0, length=8)
    assert pipe.transfer(hello) is None
    pipe = StartupPipe(application)
    cpu = pipe.cpu
    events = []
    flash, transactions = install_spi(cpu, startup=events, factory_gpio=standalone)
    if standalone:
        model_clock_checks(cpu, events, passes=False)
    _, (boot_address, boot), _, _, _ = diagnostic_layout(stock, standalone=standalone, registers=registers)
    wait_instruction = b"\x30\xbf"
    assert boot.count(wait_instruction) == 1
    boot_reader(pipe, boot_address + boot.index(wait_instruction), keys=keys)
    pipe.interrupt(bus_status=USB_RESET)
    assert pipe.transfer(hello) is None  # Configured USB is required too.
    enumerate_device(pipe, USB_CONFIG)
    assert not transactions
    expected_gpio = FACTORY_GPIO_EVENTS if standalone else []
    assert events == [*expected_gpio, "PJ2 low", "factory delay", "SSI3 initialized"]
    signature = b"KDJ3" if registers else (b"KDJ2" if standalone else b"KDJ1")
    assert pipe.transfer(hello) == signature + IDENTITY + b"\0"
    assert transactions == [b"\x9f\0\0\0"]

    for invalid in (
        request(0x40, 0xa1, length=16), request(0xc1, 0xa1, length=16),
        request(0xc0, 0xa0, value=1, length=8), request(0xc0, 0xa0, length=7),
        request(0xc0, 0xa1, length=0), request(0xc0, 0xa1, length=61),
        request(0xc0, 0xa1, index=0x0f, length=1),
        request(0xc0, 0xa1, value=0xffff, index=0x0e, length=2),
        request(0xc0, 0xa1, value=0xfffe, index=0xffff, length=16),
        request(0xc0, 0xa2, length=16),
        request(0x01, 11, value=1, index=2), request(0x21, 1, length=2),
        request(0xc0, 0xa0, index=1, length=REGISTER_REPLY_BYTES),
        request(0xc0, 0xa0, length=REGISTER_REPLY_BYTES + 1),
    ):
        assert pipe.transfer(invalid) is None, invalid.hex()
    assert len(transactions) == 1

    for start, length in ((0, 1), (0, 60), (0xfffe, 60), (DATA_LIMIT - 60, 60),
                          (DATA_LIMIT - 1, 1), (0, 60)):
        assert pipe.transfer(request(0xc0, 0xa1, start & 0xffff, start >> 16, length)) == (
            flash[start:start + length])
        assert pipe.packets == [flash[start:start + length]]
        assert transactions[-1] == b"\x03" + start.to_bytes(3, "big") + bytes(length)
        assert read(cpu, MODE, 1) == b"\x00" and read(cpu, STATE + 8, 2) == b"\0\0"
    print("Native USB OUT setup to native SPI read to native USB IN passed.")
    print("Coverage: factory GPIO preamble, vendor-only enumeration, address bounds and USB error recovery.")

    if registers:
        test_register_reply(pipe, IDENTITY)
        with_no_id = StartupPipe(application)
        init_events = []
        no_id_flash, no_id_transactions = install_spi(
            with_no_id.cpu, startup=init_events, factory_gpio=True, identity=bytes(3))
        model_clock_checks(with_no_id.cpu, init_events, passes=False)
        boot_reader(with_no_id, boot_address + boot.index(wait_instruction), keys=keys)
        with_no_id.interrupt(bus_status=USB_RESET)
        enumerate_device(with_no_id, USB_CONFIG)
        test_register_reply(with_no_id, bytes(3))
        samples = read_diagnostic(lambda *args: with_no_id.transfer(request(*args)))
        assert samples["jedec_id"] == "00 00 00"
        assert list(samples["samples"]) == ["0x000000", "0x000100", "0x001000", "0x0effc4"]
        for address, sample in samples["samples"].items():
            offset = int(address, 16)
            assert sample == {"bytes": no_id_flash[offset:offset + CHUNK_BYTES].hex(" "), "matched": True}
        assert [packet[0] for packet in no_id_transactions[-9:]] == [0x9f] + [0x03] * 8
        try:
            read_identity(lambda *args: with_no_id.transfer(request(*args)))
        except RuntimeError as error:
            assert "00 00 00" in str(error)
        else:
            raise AssertionError("Full dump accepted an invalid JEDEC ID")
        print("SPI/GPIO register snapshots are read-only and available with an all-zero JEDEC response.")
        print("Both passes of the four SPI samples are collected even if the JEDEC response is zero.")

    if full:
        def usb_control(kind, code, value, index, length):
            reply = pipe.transfer(request(kind, code, value, index, length))
            assert reply is not None
            return reply

        def progress(number, done, total):
            print(f"Read {number}: {done}/{total}", flush=True)

        first = len(transactions)
        identity = read_identity(usb_control)
        assert identity == (signature, IDENTITY)
        payload = capture(usb_control, identity, progress)
        assert payload == flash
        assert len(transactions) - first == 3 + 2 * (DATA_LIMIT // CHUNK_BYTES)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "flash.bin"
            save_new(path, payload)
            assert path.read_bytes() == flash
            try:
                save_new(path, bytes(1))
            except FileExistsError:
                assert path.read_bytes() == flash
            else:
                raise AssertionError("Capture would overwrite the existing file")
        print("Mac collector read the full range twice via the emulated firmware and verified the local file.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path)
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--standalone", action="store_true")
    parser.add_argument("--registers", action="store_true")
    args = parser.parse_args()
    test(args.stock.read_bytes(), full=args.full, standalone=args.standalone, registers=args.registers)
