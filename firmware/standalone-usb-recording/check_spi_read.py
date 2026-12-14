"""Verify the stock external-flash read functions on an isolated SSI3 model."""

import argparse
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP,
)

from check_recording import VSB_SHA, call, fixture, read

ROM = 0x01000000
SSI3 = 0x4000b000
GPIOD = 0x40007000
GPIOJ = 0x4003d000
READ_ID = 0xd7d0
READ_DATA = 0xd7f4
BUFFER = 0x20005200
DATA_LIMIT = 0xf0000  # Factory diagnostic range; not a capacity claim.
IDENTITY = bytes.fromhex("ef4014")  # Synthetic test data.
FACTORY_GPIO_EVENTS = [
    "PB3 low", "PD7 low", "PD6 high", "PA3 frame check",
    "PD6 low", "PD7 high", "PF6 high", "PH5 frame check", "PF6 low",
]


def install_spi(cpu, startup=None, *, factory_gpio=False, identity=IDENTITY, flash=None, backend=None,
                recovery_delays=None, board_gpio=None, usb_startup=False, expected_startup=None,
                rom_callback_offset=None):
    if usb_startup:
        gpio, = unpack("<I", read(cpu, ROM+0x20, 4))
        irq, = unpack("<I", read(cpu, ROM+0x48, 4))
        ssi, sysctl, callback_base = ROM+0x600, ROM+0x700, ROM+0xe00
    else:
        cpu.mem_map(ROM, 0x1000)
        gpio, ssi, sysctl, irq, callback_base = ROM+0x100, ROM+0x200, ROM+0x300, ROM+0x400, ROM+0x800
    if rom_callback_offset is not None:
        callback_base = ROM + rom_callback_offset
    cpu.mem_write(ROM + 0x20, pack("<I", gpio))
    cpu.mem_write(ROM + 0x18, pack("<I", ssi))
    cpu.mem_write(ROM + 0x44, pack("<I", sysctl))
    transactions = []
    selected = None
    result = None
    if expected_startup is None:
        expected_startup = ["PJ2 low", "factory delay", "SSI3 initialized"]
        if factory_gpio:
            expected_startup[:0] = FACTORY_GPIO_EVENTS
    gpio_events = {
        (0x40005000, 8, 0): "PB3 low",
        (GPIOD, 0x40, 0): "PD6 low",
        (GPIOD, 0x40, 0x40): "PD6 high",
        (GPIOD, 0x80, 0): "PD7 low",
        (GPIOD, 0x80, 0x80): "PD7 high",
        (0x40025000, 0x40, 0): "PF6 low",
        (0x40025000, 0x40, 0x40): "PF6 high",
    }
    # Hash-derived pages expose address-byte errors, wrap and duplicate reads.
    if backend is not None:
        if flash is not None or identity != IDENTITY:
            raise ValueError("set image and identity on the simulated NOR backend")
        flash = backend.data
    elif flash is None:
        flash = b"".join(sha256(pack("<I", block)).digest() for block in range(DATA_LIMIT // 32))
    elif len(flash) != DATA_LIMIT:
        raise ValueError("expected the complete factory diagnostic range")

    def gpio_write(cpu, _address, _size, _context):
        nonlocal selected
        port = cpu.reg_read(UC_ARM_REG_R0)
        mask = cpu.reg_read(UC_ARM_REG_R1)
        value = cpu.reg_read(UC_ARM_REG_R2)
        if board_gpio is not None and board_gpio(port, mask, value):
            return
        if factory_gpio and (port, mask, value) in gpio_events:
            startup.append(gpio_events[(port, mask, value)])
            return
        if port == GPIOJ:
            assert startup is not None
            assert mask == 4 and value == 0
            startup.append("PJ2 low")
            return
        assert port == GPIOD
        assert mask == 2   # PD1 chip select.
        if value:
            assert result is None
            if selected is not None:
                assert selected
                transactions.append(bytes(selected))
                selected = None
                if backend is not None:
                    backend.finish(transactions[-1])
        else:
            assert selected is None
            selected = bytearray()

    def ssi_put(cpu, _address, _size, _context):
        nonlocal result
        if startup is not None:
            assert startup == expected_startup
        assert cpu.reg_read(UC_ARM_REG_R0) == SSI3
        assert selected is not None and result is None
        selected.append(cpu.reg_read(UC_ARM_REG_R1))
        if backend is not None:
            result = backend.exchange(selected)
            return
        opcode = selected[0]
        if opcode not in (0x9f, 0x03):
            raise AssertionError(f"Unexpected SPI command {opcode:#x} in read-only fixture")
        result = 0
        if opcode == 0x9f and len(selected) > 1:
            result = identity[len(selected) - 2]
        elif opcode == 0x03 and len(selected) > 4:
            address = int.from_bytes(selected[1:4], "big") + len(selected) - 5
            result = flash[address]

    def ssi_idle(cpu, _address, _size, _context):
        assert cpu.reg_read(UC_ARM_REG_R0) == SSI3
        cpu.reg_write(UC_ARM_REG_R0, 0)

    def ssi_get(cpu, _address, _size, _context):
        nonlocal result
        assert cpu.reg_read(UC_ARM_REG_R0) == SSI3 and result is not None
        cpu.mem_write(cpu.reg_read(UC_ARM_REG_R1), pack("<I", result))
        result = None

    def configure_ssi(cpu, _address, _size, _context):
        assert tuple(cpu.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1,
                                                   UC_ARM_REG_R2, UC_ARM_REG_R3)) == (
            SSI3, 80_000_000, 3, 0)
        assert read(cpu, cpu.reg_read(UC_ARM_REG_SP), 8) == pack("<II", 10_000_000, 8)
        if startup is not None:
            startup.append("SSI3 initialized")

    def system_clock(cpu, _address, _size, _context):
        cpu.reg_write(UC_ARM_REG_R0, 80_000_000)

    def unused_register(_cpu, _address, _size, _context):
        pass

    def delay(cpu, _address, _size, _context):
        count = cpu.reg_read(UC_ARM_REG_R0)
        if recovery_delays is not None and count == 26_666:
            assert startup == expected_startup
            recovery_delays.append(count)
            return
        assert startup is not None and count == 2_666_666
        startup.append("factory delay")

    cpu.mem_write(ROM + 0x48, pack("<I", irq))
    for index, (table, offset, hook) in enumerate(
        ((gpio, 0, gpio_write), (gpio, 0x38, unused_register), (gpio, 0x3c, unused_register),
         (gpio, 0x4c, unused_register), (gpio, 0x68, unused_register), (gpio, 0x70, unused_register),
         (sysctl, 0x18, unused_register), (sysctl, 0x60, system_clock), (sysctl, 0x88, delay),
         (irq, 0x04, unused_register), (irq, 0x08, unused_register),
         (ssi, 0, ssi_put), (ssi, 0x04, configure_ssi), (ssi, 0x08, unused_register),
         (ssi, 0x38, ssi_idle), (ssi, 0x24, ssi_get), (ssi, 0x28, ssi_idle))
    ):
        if usb_startup and (table, offset) in ((gpio, 0x70), (irq, 0x04), (irq, 0x08)):
            continue
        entry = callback_base + 2 * index
        cpu.mem_write(table + offset, pack("<I", entry | 1))
        cpu.mem_write(entry, b"\x70\x47")
        cpu.hook_add(UC_HOOK_CODE, hook, begin=entry, end=entry)
    return flash, transactions


def test(stock):
    cpu = fixture(stock, None)
    flash, transactions = install_spi(cpu)

    cpu.reg_write(UC_ARM_REG_R0, BUFFER)
    call(cpu, READ_ID)
    assert read(cpu, BUFFER, 3) == IDENTITY and transactions == [b"\x9f\0\0\0"]
    for start, length in ((0, 32), (0xfe, 8), (0xfffc, 32), (DATA_LIMIT - 512, 512)):
        sentinels = b"\xa5" * (length + 2)
        cpu.mem_write(BUFFER - 1, sentinels)
        cpu.reg_write(UC_ARM_REG_R0, start)
        cpu.reg_write(UC_ARM_REG_R1, length)
        cpu.reg_write(UC_ARM_REG_R2, BUFFER)
        call(cpu, READ_DATA)
        expected = sentinels[:1] + flash[start:start + length] + sentinels[-1:]
        assert read(cpu, BUFFER - 1, length + 2) == expected
        assert transactions[-1] == b"\x03" + start.to_bytes(3, "big") + bytes(length)
    print("Stock SPI read functions issued only JEDEC ID (9f) and read (03).")
    print("Synthetic bytes matched across address boundaries and in the last 512 bytes of the factory test range.")
    print("Flash identity, data and SSI timing were simulated; no device queried.")
    try:
        call(cpu, 0xd83c)  # Factory WREN must fail in the default fixture.
    except AssertionError as error:
        assert "read-only fixture" in str(error)
    else:
        raise AssertionError("Default read-only fixture accepted WREN")

    from offline_spi_nor import OfflineSectorNOR, WEL

    backend = OfflineSectorNOR(flash)
    cpu = fixture(stock, None)
    shared_image, active = install_spi(cpu, backend=backend)
    cpu.reg_write(UC_ARM_REG_R0, BUFFER)
    call(cpu, READ_ID)
    assert read(cpu, BUFFER, 3) == backend.identity and shared_image is backend.data
    call(cpu, 0xd83c)
    call(cpu, 0xd88c)  # Factory RDSR
    assert cpu.reg_read(UC_ARM_REG_R0) == WEL and active == [b"\x9f\0\0\0", b"\x06", b"\x05\0"]
    try:
        call(cpu, 0xd84e)  # No status register writes, even in the recovery model.
    except ValueError as error:
        assert "forbidden NOR opcode" in str(error)
    else:
        raise AssertionError("Recovery backend accepted a status-register write")
    assert shared_image == flash
    print("Default fixture rejected WREN. Opt-in NOR reported WEL and blocked a native status-register write.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vsb", type=Path)
    args = parser.parse_args()
    image = args.vsb.read_bytes()
    assert sha256(image).hexdigest() == VSB_SHA
    test(image[256:])
