"""Run bounded stock KAOSS DJ 1.06 instructions on synthetic RAM, with no hardware."""
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (
    UC_ARM_REG_C1_C0_2, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP,
    UC_CPU_ARM_CORTEX_M4,
)

BASE = 0x5000
RAM = 0x20000000
STOP = RAM + 0x7000
STACK = RAM + 0x7ff8
STATE = RAM + 0x1c00
INPUT = STATE + 0x14c
OUTPUT = STATE + 0x18c
PLAY_QUEUE = STATE + 0x28
RECORD_QUEUE = STATE + 0x30
PLAY_STORAGE = RAM + 0x2b4c
RECORD_STORAGE = RAM + 0x334c
USB_BUFFER = RAM + 0x6000
GAIN = RAM + 0x2a2c
SAMPLES = (0x12345600, -0x12345600, 0x11000000, -0x15000000,
           -0x5550, 0x23400000, -0x10100000, 0x60000000,
           0x100, -0x100, 0x44000000, -0x44000000,
           0x00120000, -0x00120000, 0x10000000, -0x10000000)
BLOCK = pack("<16i", *SAMPLES)
STEREO_AFTER_TRUNCATE = b"".join(
    ((SAMPLES[n + ch] & 0xffffffff) >> 8).to_bytes(3, "little")
    for n in range(0, 16, 4) for ch in range(2)
)


def machine(firmware, used=0, write_index=0):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
    cpu.mem_map(BASE, len(firmware))
    cpu.mem_write(BASE, firmware)
    cpu.mem_map(RAM, 0x8000)
    cpu.mem_write(INPUT, BLOCK)
    cpu.mem_write(OUTPUT, bytes([0x5a]) * 64)
    cpu.mem_write(PLAY_QUEUE, pack("<4BI", 0, 0, 0, 127, PLAY_STORAGE))
    cpu.mem_write(RECORD_QUEUE, pack("<4BI", write_index, 0, used, 127, RECORD_STORAGE))
    # Stable gains. Deliberately distinct, with no active ramp.
    cpu.mem_write(GAIN + 2, pack("<hh", 8192, 4096))
    cpu.reg_write(UC_ARM_REG_C1_C0_2, 0x00f00000)
    return cpu


def call(cpu, address):
    cpu.reg_write(UC_ARM_REG_LR, STOP | 1)
    cpu.reg_write(UC_ARM_REG_SP, STACK)
    cpu.emu_start(address | 1, STOP, timeout=2_000_000, count=50_000)
    assert cpu.reg_read(UC_ARM_REG_PC) == STOP, hex(cpu.reg_read(UC_ARM_REG_PC))


def read(cpu, address, n):
    return bytes(cpu.mem_read(address, n))


def test(firmware):
    baseline = machine(firmware)
    call(baseline, 0x8100)
    stock_output = read(baseline, OUTPUT, 64)
    expected = tuple(s if n % 4 < 2 else s // 2 for n, s in enumerate(SAMPLES))
    # Floor differs from truncation only for odd samples. Synthetic values on the second pair are even.
    assert stock_output == pack("<16i", *expected)
    assert read(baseline, RECORD_QUEUE + 2, 1) == b"\0"
    print("Standalone callback 0x8100 applied gains and produced the expected four-channel block.")

    # Invoke two unmodified functions in a proposed order. This is not a ROM patch.
    tap = machine(firmware)
    call(tap, 0x7da0)
    call(tap, 0x8100)
    assert read(tap, RECORD_STORAGE, 64) == BLOCK
    assert read(tap, OUTPUT, 64) == stock_output
    assert read(tap, RECORD_QUEUE, 4) == bytes([4,0,4,127])
    print("Pre-gain record enqueue preserved the stock output byte-for-byte for the same input.")

    post_gain = machine(firmware)
    post_gain.mem_write(GAIN + 2, pack("<hh", 4096, 4096))
    call(post_gain, 0x8100)
    attenuated_output = read(post_gain, OUTPUT, 64)
    call(post_gain, 0x7da0)
    assert read(post_gain, RECORD_STORAGE, 64) == attenuated_output
    assert read(post_gain, OUTPUT, 64) == attenuated_output
    assert attenuated_output != BLOCK
    print("Enqueue after the stock callback captured the MCU-attenuated block with local output intact.")

    saturated = machine(firmware, used=126, write_index=126)
    call(saturated, 0x7da0)
    call(saturated, 0x8100)
    assert read(saturated, OUTPUT, 64) == stock_output
    assert read(saturated, RECORD_QUEUE, 4) == bytes([127,0,127,127])
    assert read(saturated, RECORD_STORAGE + 126 * 16, 16) == BLOCK[:16]
    assert read(saturated, RECORD_STORAGE + 127 * 16, 16) == bytes(16)
    print("Near-full ring accepted one frame, dropped the remaining three, and left stock output intact.")

    wrapped = machine(firmware, used=0, write_index=126)
    call(wrapped, 0x7da0)
    assert read(wrapped, RECORD_STORAGE + 126 * 16, 32) == BLOCK[:32]
    assert read(wrapped, RECORD_STORAGE, 32) == BLOCK[32:]
    assert read(wrapped, RECORD_QUEUE, 4) == bytes([2,0,4,127])
    print("Four-frame enqueue wrapped through slot 127 back to slot 0.")

    # Synthetic ready flag and one active OUT-to-host USB packet under construction.
    # No USB hardware, IRQ, or clock is emulated.
    tap.mem_write(RAM + 0x400, b"\1")
    for offset, value in ((5, 1), (7, 12), (9, 1), (13, 1)):
        tap.mem_write(STATE + offset, bytes([value]))
    tap.mem_write(STATE + 0x12, pack("<H", 48))
    tap.mem_write(STATE + 0x20, pack("<I", USB_BUFFER))
    tap.mem_write(PLAY_STORAGE, bytes([0xcc]) * 128)
    call(tap, 0x7ef8)
    assert read(tap, USB_BUFFER, 24) == STEREO_AFTER_TRUNCATE
    assert read(tap, OUTPUT, 64) == stock_output
    assert read(tap, STATE + 8, 1) == b"\0"
    assert read(tap, PLAY_QUEUE + 2, 1) == b"\x08"
    assert read(tap, PLAY_STORAGE, 128) == bytes(128)
    print("Stock USB service encoded only channels 0/1. With host playback inactive it still queued eight silent playback frames.")
    print("The synthetic local output stayed byte-identical. No device mix content or USB timing was tested.")


if __name__ == "__main__":
    vsb = Path(sys.argv[1]).read_bytes()
    assert sha256(vsb).hexdigest() == "a15e48a3926e47bcb90dae2f6b2657a8adde3b102c687e0efabbba115156a2e5"
    test(vsb[256:])
