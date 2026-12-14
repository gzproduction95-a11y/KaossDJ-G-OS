"""Check the Master-return command at the real Standalone and Controller call sites."""

import argparse
from hashlib import sha256
from pathlib import Path
from struct import pack

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R4, UC_ARM_REG_R5

from check_ep0 import ControlPipe
from check_integrated import BOOT_PINS, audio_tick, test_control_table, test_update_entry
from check_recording import MODE, VSB_SHA, read, return_from_boundary
from firmware_layout import build_application

SOURCE_COMMAND = b"\xb6\x71\x00"


def trace_control_update(application, caller, mode, audio_return):
    pipe = ControlPipe(application)
    cpu = pipe.cpu
    cpu.mem_write(BOOT_PINS, pack("<I", 8 if mode == 1 else 0))
    pipe.service(0x77b8)  # Populate the native control table before running its update.
    cpu.mem_write(MODE, bytes([mode]))
    cpu.mem_write(MODE + 0x0c, bytes([audio_return]))
    initial_pcm = audio_tick(pipe, 0x8100)
    messages = []

    def observe_uart(cpu, address, size, data):
        messages.append(read(cpu, cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_R1)))
        return_from_boundary(cpu, address, size, data)

    cpu.hook_add(UC_HOOK_CODE, observe_uart, begin=0xc7a2, end=0xc7a2)
    cpu.hook_add(UC_HOOK_CODE, return_from_boundary, begin=0xb50c, end=0xb50c)
    entry, resume, mode_register = caller
    if mode_register == UC_ARM_REG_R5:
        cpu.reg_write(UC_ARM_REG_R4, MODE + 0x38)
    cpu.reg_write(mode_register, MODE)
    cpu.emu_start(entry | 1, resume, count=10_000)
    assert cpu.reg_read(UC_ARM_REG_PC) == resume
    assert read(cpu, MODE, 1) == bytes([mode])
    assert audio_tick(pipe, 0x8100) == initial_pcm
    return messages


def test(stock):
    recording = build_application(stock)
    master_return = build_application(stock, master_return=True)
    for caller in ((0x74be, 0x74d0, UC_ARM_REG_R4), (0x7acc, 0x7b0a, UC_ARM_REG_R5)):
        original = trace_control_update(recording, caller, mode=0, audio_return=0)
        assert original and all(message[:2] != SOURCE_COMMAND[:2] for message in original)
        selected = trace_control_update(master_return, caller, mode=0, audio_return=0)
        assert selected == original + [SOURCE_COMMAND]
        for flag in (0, 1):
            expected = trace_control_update(recording, caller, mode=1, audio_return=flag)
            assert bytes([0xb6, 0x71, flag ^ 1]) in expected
            assert trace_control_update(master_return, caller, mode=1, audio_return=flag) == expected
    test_control_table(stock, master_return)
    test_update_entry(stock, master_return)
    print("Both Standalone control refresh paths retain all stock UART messages and add the Master-return selection.")
    print("Controller source selection, app mode and modeled local PCM are unchanged.")
    print("The external audio board's response is outside this model.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vsb", type=Path)
    args = parser.parse_args()
    vsb = args.vsb.read_bytes()
    assert sha256(vsb).hexdigest() == VSB_SHA
    test(vsb[256:])
