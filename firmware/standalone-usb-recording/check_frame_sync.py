"""Run the factory frame-sync period check against synthetic pin and timer inputs."""

import argparse
from hashlib import sha256
from pathlib import Path
from struct import pack

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

from check_recording import VSB_SHA, call, fixture

ROM_GPIO_TABLE = 0x01000020
GPIO_PIN_READ = 0x01000800
SYSTICK_CURRENT = 0xe000e018
CHECK_PERIOD = 0x9516


def check_pin(stock, port, mask, expected_period, supplied_period, phase):
    cpu = fixture(stock, None)
    cpu.mem_map(0x01000000, 0x1000)
    cpu.mem_map(0xe000e000, 0x1000)
    gpio_table = 0x01000100
    cpu.mem_write(ROM_GPIO_TABLE, pack("<I", gpio_table))
    cpu.mem_write(gpio_table + 0x2c, pack("<I", GPIO_PIN_READ | 1))
    cpu.mem_write(GPIO_PIN_READ, b"\x70\x47")  # bx lr
    cycles = phase

    def read_pin(cpu, _address, _size, _user_data):
        nonlocal cycles
        assert cpu.reg_read(UC_ARM_REG_R0) == port
        assert cpu.reg_read(UC_ARM_REG_R1) == mask
        cycles += 8  # Sample an ideal square wave at a fixed polling interval.
        level = mask if cycles % supplied_period < supplied_period // 2 else 0
        cpu.reg_write(UC_ARM_REG_R0, level)
        cpu.mem_write(SYSTICK_CURRENT, pack("<I", 0xffffff - cycles))

    cpu.hook_add(UC_HOOK_CODE, read_pin, begin=GPIO_PIN_READ, end=GPIO_PIN_READ)
    cpu.reg_write(UC_ARM_REG_R0, port)
    cpu.reg_write(UC_ARM_REG_R1, mask)
    cpu.reg_write(UC_ARM_REG_R2, expected_period)
    call(cpu, CHECK_PERIOD)
    return cpu.reg_read(UC_ARM_REG_R0) == 1


def test(stock):
    inputs = (
        ("SSI0 FSS, PA3", 0x40004000, 0x08, 44100, 0x1c5),
        ("SSI2 FSS, PH5", 0x40027000, 0x20, 48000, 0x1a0),
    )
    for label, port, mask, sample_rate, expected in inputs:
        word_sync = round(80_000_000 / (sample_rate * 4))
        lrck = round(80_000_000 / sample_rate)
        for phase in (0, 123, 327):
            assert check_pin(stock, port, mask, expected, word_sync, phase)
            assert not check_pin(stock, port, mask, expected, lrck, phase)
        print(f"{label}: factory target {expected} ticks, accepted 4×fs ({word_sync} ticks), rejected LRCK ({lrck} ticks).")
    print("GPIO clock levels, polling interval and SysTick values were modeled. No device operation.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vsb", type=Path)
    args = parser.parse_args()
    image = args.vsb.read_bytes()
    assert sha256(image).hexdigest() == VSB_SHA
    test(image[256:])
