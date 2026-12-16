"""Follow PB3 from the factory startup write through opt-in SPI enumeration."""

import argparse
from hashlib import sha256
from itertools import combinations
from pathlib import Path
from struct import pack, unpack

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
    UC_ARM_REG_R4, UC_ARM_REG_SP,
)

from build_spi_diagnostic import USB_CONFIG, build_spi_image, diagnostic_layout, standalone_chord
from check_ep0 import ControlPipe, enumerate_device, request
from check_integrated import (
    BOOT_PINS, GPIO_ROM, SOFT_CONNECT, SYSCTL, USB_POWER, USB_RESET, StartupPipe,
    read_sysctl_bit, test_control_table, test_update_entry, write_sysctl_bit,
)
from check_recording import read, return_from_boundary
from check_spi_diagnostic import model_clock_checks, test_controller_support, test_factory_fallback, test_register_reply
from check_spi_read import FACTORY_GPIO_EVENTS, IDENTITY, ROM, install_spi
from read_spi_diagnostic import capture, read_identity
from firmware_layout import APP_ADDRESS

SERVICE_FLAG = 0x20002400
KEY_SCAN = 0x20001ba8
STACK = 0x20005ff8


def test_key_precedence(stock, application, boot):
    # Run both native key functions, including the table mask and the return
    # to 0xc9be. Exhaust every subset of the five stock service keys.
    factory, trial = ControlPipe(stock), ControlPipe(application)
    masks = []
    for logical in (0x2b, 0x5a, 0x17, 0x18, 0x1b):
        factory.cpu.reg_write(UC_ARM_REG_R0, logical)
        factory.service(0x9f32)
        masks.append(factory.cpu.reg_read(UC_ARM_REG_R0))
    assert all(mask and mask & (mask - 1) == 0 for mask in masks) and len(set(masks)) == len(masks)
    assert masks[0] | masks[1] == standalone_chord(stock)
    for mode in (0, 1):
        for size in range(len(masks) + 1):
            for pressed in combinations(masks, size):
                keys = sum(pressed)
                service = keys == standalone_chord(stock) and mode == 0
                for pipe in (factory, trial):
                    cpu = pipe.cpu
                    cpu.mem_write(KEY_SCAN, pack("<I", keys))
                    cpu.mem_write(BOOT_PINS, pack("<I", mode << 3))
                    cpu.mem_write(SERVICE_FLAG, b"\xa5")
                    cpu.reg_write(UC_ARM_REG_SP, STACK)
                    end = boot if pipe is trial and service else 0xc9be
                    cpu.emu_start(0xc9b7, end, count=1_000)
                    assert cpu.reg_read(UC_ARM_REG_PC) == end and cpu.reg_read(UC_ARM_REG_SP) == STACK
                if service:
                    assert read(trial.cpu, SERVICE_FLAG, 1) == b"\x53"
                    assert read(factory.cpu, SERVICE_FLAG, 1) == b"\0"
                else:
                    assert read(trial.cpu, SERVICE_FLAG, 1) == read(factory.cpu, SERVICE_FLAG, 1)
                    assert trial.cpu.reg_read(UC_ARM_REG_R0) == factory.cpu.reg_read(UC_ARM_REG_R0)
    print("All 64 startup key/mode combinations retained factory decisions except exact Standalone A+B.")


def trace_start(application, keys, controller, end, *, factory_test=False, flash_image=None,
                identity=IDENTITY, stuck_clocks=None, backend=None, recovery_delays=None,
                initial_sram=(), spi_events=None, initialize_ram=False, reset_cause=0, ipl=None,
                allow_provision_writes=False):
    pipe = StartupPipe(application,boot=ipl)
    cpu = pipe.cpu
    events, pb3 = [], []
    flash, transactions = install_spi(cpu, startup=events, factory_gpio=True, identity=identity,
                                      flash=flash_image, backend=backend, recovery_delays=recovery_delays,
                                      expected_startup=spi_events,rom_callback_offset=0xb00)
    clock_inputs = {(0x40004000, 8): "PA3 frame check", (0x40027000, 32): "PH5 frame check"}
    if stuck_clocks is None:
        model_clock_checks(cpu,events,passes=False,forbid_spi_writes=not allow_provision_writes)
    else:
        assert set(stuck_clocks) == set(clock_inputs) and all(v in (0, 1) for v in stuck_clocks.values())
        def observe_clock_check(cpu, _address, _size, _data):
            port = cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_R1)
            events.append(clock_inputs[port])
        cpu.hook_add(UC_HOOK_CODE, observe_clock_check, begin=0x9516, end=0x9516)
    if factory_test:
        # The stock checksum reads the undumped boot region. Dummy bytes let
        # that comparison run; its result is not evidence about the real IPL.
        cpu.mem_map(0, APP_ADDRESS)
        cpu.hook_add(UC_HOOK_CODE, return_from_boundary, begin=0xd65e, end=0xd65e)
    cpu.mem_map(SYSCTL, 0x1000)
    cpu.mem_write(SYSCTL+0x5c,pack("<I",reset_cause))
    cpu.mmio_map(0x43fc0000, 0x20000, read_sysctl_bit, None, write_sysctl_bit, None)
    cpu.mem_map(0xe000e000, 0x1000)
    cpu.mem_write(0xe000ed08, pack("<I", 0x20000000))
    table, = unpack("<I", read(cpu, GPIO_ROM, 4))
    old_write, = unpack("<I", read(cpu, table, 4))
    write_pin, read_pin = ROM + 0x600, ROM + 0x604
    cpu.mem_write(write_pin, b"\x70\x47")
    cpu.mem_write(read_pin, b"\x70\x47")
    cpu.mem_write(table, pack("<I", write_pin | 1))
    cpu.mem_write(table + 0x2c, pack("<I", read_pin | 1))

    def gpio_write(cpu, _address, _size, _arg):
        if (cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_R1)) == (0x40005000, 8):
            level = cpu.reg_read(UC_ARM_REG_R2)
            assert level in (0, 8)
            pb3.append(level)
            if level:  # The diagnostic SSI fixture only expects low on this pin.
                return
        cpu.reg_write(UC_ARM_REG_PC, old_write)

    def gpio_read(cpu, _address, _size, _arg):
        port, mask = cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_R1)
        if stuck_clocks is not None and (port, mask) in stuck_clocks:
            cpu.reg_write(UC_ARM_REG_R0, mask if stuck_clocks[port, mask] else 0)
        elif (port, mask) == (0x40027000, 8):
            cpu.reg_write(UC_ARM_REG_R0, 0 if controller else 8)
        else:
            assert (port, mask) == (0x40005000, 1)
            cpu.reg_write(UC_ARM_REG_R0, 1)

    cpu.hook_add(UC_HOOK_CODE, gpio_write, begin=write_pin, end=write_pin)
    cpu.hook_add(UC_HOOK_CODE, gpio_read, begin=read_pin, end=read_pin)
    # Substitute the panel scan at its hardware boundary. The factory mode
    # debouncer, mask, key decoder, PB3 writes and downstream ROM calls execute.
    cpu.hook_add(UC_HOOK_CODE, return_from_boundary, begin=0x9df2, end=0x9df2)
    if initialize_ram:
        ControlPipe.service(pipe,0xd944,instruction_limit=500_000)
    cpu.mem_write(KEY_SCAN, pack("<I", keys))
    for address,data in initial_sram:
        cpu.mem_write(address,data)
    cpu.reg_write(UC_ARM_REG_R4, GPIO_ROM)
    cpu.reg_write(UC_ARM_REG_SP, STACK)
    instructions = (6_000_000 if stuck_clocks is not None else
                    300_000 if factory_test or initial_sram else 30_000)
    cpu.emu_start(0xc9a1, end, count=instructions)
    assert cpu.reg_read(UC_ARM_REG_PC) == end, hex(cpu.reg_read(UC_ARM_REG_PC))
    assert read(cpu, BOOT_PINS, 1)[0] & 8 == controller << 3
    return pipe, pb3, events, flash, transactions


def test(vsb, artifact, *, full=False):
    stock = vsb[256:]
    for name, standalone, registers in (
        ("KaossDJ_1.06_SPI_Read_Diagnostic_TEST.vsb", False, False),
        ("KaossDJ_1.06_Standalone_SPI_OptIn_OFFLINE.vsb", True, False),
        ("KaossDJ_1.06_Standalone_SPI_Registers_OFFLINE.vsb", True, True),
    ):
        previous = build_spi_image(vsb, standalone=standalone, registers=registers)
        assert previous == Path(__file__).with_name(name).read_bytes()
    previous_app = previous[256:]
    image = build_spi_image(vsb, standalone=True, registers=True, early_keys=True)
    if artifact is not None:
        assert artifact.read_bytes() == image
    app = image[256:]
    assert image[:256] == vsb[:256]
    old_layout = diagnostic_layout(stock, standalone=True, registers=True)
    new_layout = diagnostic_layout(stock, standalone=True, registers=True, early_keys=True)
    for index in (0, 2):  # Native EP0 handler and USB descriptor, including addresses.
        assert new_layout[index] == old_layout[index]
        address, block = new_layout[index]
        offset = address - APP_ADDRESS
        assert previous_app[offset:offset + len(block)] == app[offset:offset + len(block)] == block
    boot, code = new_layout[1]
    assert code.count(b"\x30\xbf") == 1
    early_wait = boot + code.index(b"\x30\xbf")
    late_boot, late_code = old_layout[1]
    late_wait = late_boot + late_code.index(b"\x30\xbf")
    keys = standalone_chord(stock)
    test_key_precedence(stock, app, boot)
    test_update_entry(stock, app)
    test_factory_fallback(app)
    test_control_table(stock, app)
    test_controller_support(stock, app, keys)
    for controller, chord in ((False, 0), (True, 0), (True, keys)):
        for firmware in (stock, app):
            _, levels, _, _, _ = trace_start(firmware, chord, controller, 0xca04)
            assert levels == [0, 8]
    _, levels, _, _, _ = trace_start(previous_app, keys, False, late_wait)
    assert levels == [0, 8, 0]
    key_pipe = ControlPipe(stock)
    stock_service = 0
    for key in (0x17, 0x18, 0x1b):
        key_pipe.cpu.reg_write(UC_ARM_REG_R0, key)
        key_pipe.service(0x9f32)
        stock_service |= key_pipe.cpu.reg_read(UC_ARM_REG_R0)
    reference, stock_levels, stock_events, _, stock_spi = trace_start(
        stock, stock_service, False, 0x9678, factory_test=True)
    assert read(reference.cpu, SERVICE_FLAG, 1) == b"\x7f" and not stock_spi
    pipe, levels, events, flash, transactions = trace_start(app, keys, False, early_wait)
    assert levels == stock_levels == [0]
    assert events == stock_events == [*FACTORY_GPIO_EVENTS, "PJ2 low", "factory delay", "SSI3 initialized"]
    assert read(pipe.cpu, SERVICE_FLAG, 1) == b"\x53" and not transactions
    assert pipe.registers[USB_POWER] & SOFT_CONNECT
    pipe.interrupt(bus_status=USB_RESET)
    enumerate_device(pipe, USB_CONFIG)
    test_register_reply(pipe, IDENTITY)
    reads = [(0, 60), (0x100, 60), (0x1000, 60), (0xfffe, 60),
             (len(flash) - 60, 60), (len(flash) - 1, 1)]
    for start, length in reads:
        assert pipe.transfer(request(0xc0, 0xa1, start & 0xffff, start >> 16, length)) == flash[start:start + length]
    for invalid in (request(0xc0, 0xa1), request(0xc0, 0xa1, length=61), request(0x40, 0xa1, length=1),
                    request(0xc0, 0xa1, 0xffff, 0x0e, 2), request(0xc0, 0xa1, index=0x0f, length=1),
                    request(0xc0, 0xa0, length=41), request(0xc0, 0xa0, value=1, length=8)):
        assert pipe.transfer(invalid) is None
    assert [packet[0] for packet in transactions] == [0x9f] + [3] * len(reads)
    if full:
        def control(*args):
            return pipe.transfer(request(*args))

        identity = read_identity(control)
        assert identity == (b"KDJ3", IDENTITY)
        payload = capture(control, identity, lambda n, done, total: print(
            f"Full read {n}: {done}/{total}", flush=True))
        assert payload == flash and {packet[0] for packet in transactions} == {0x9f, 0x03}
    assert levels == [0]
    print("KDJ3 Standalone A+B PB3 low-high-low; early-key variant low only through register and sample reads.")
    print("Compared with native 0x7f factory self-test up to its first ID call: identical tracked GPIO/SSI preamble.")
    print("Physical PB3 wiring, Flash ID and data remain unknown. All USB/GPIO/SPI I/O was modeled.")
    print(sha256(image).hexdigest(), "early-key image")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path)
    parser.add_argument("--artifact", type=Path)
    parser.add_argument("--full", action="store_true", help="Compare both complete simulated SPI reads")
    args = parser.parse_args()
    test(args.stock.read_bytes(), args.artifact, full=args.full)
