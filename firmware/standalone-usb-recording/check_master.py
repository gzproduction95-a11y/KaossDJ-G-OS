"""Trace a synthetic Master event through the real Standalone UI and PCM paths."""
import argparse
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1

from check_recording import (BLOCK, CALLBACK, GAIN, PLAY_QUEUE, PLAY_STORAGE, RAM, USB,
                             VSB_SHA, assemble, call, fixture, pop_packet, read,
                             return_from_boundary, stereo, stream, tick)

MODE = RAM + 0xe70
CONTROL_ACTIVE = RAM + 0xe7b
CONTROL_TABLE = RAM + 0x3b5e
CALLBACK_TABLE = 0xe474
MASTER_CONTROL = 2
PCM = 0x8100
CAPTURE_GAIN = RAM + 0x6450  # Emulator fixture. Zero keeps the unscaled capture path.


def test_master(firmware):
    cpu = fixture(firmware, assemble())
    call(cpu, 0x77b8)  # Original Standalone table initialization with mode select clear.
    assert read(cpu, MODE, 1) == b"\0"
    offset, callback, _ = unpack("<HBB", read(cpu, CONTROL_TABLE + 4 * MASTER_CONTROL, 4))
    assert read(cpu, CALLBACK_TABLE + 4 * callback, 4) == pack("<I", 0x5a41)
    assert read(cpu, CONTROL_TABLE + 4 * 133 + offset, 5) == b"\x01\x06\x16\x00\x7f"
    cpu.mem_write(CONTROL_ACTIVE, b"\1")
    internal_messages = []
    calibration = {}

    def observe_uart(cpu, address, size, data):
        packet = read(cpu, cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_R1))
        internal_messages.append(packet)
        if len(packet) == 3 and packet[:2] == b"\xb6\x16" and packet[2] in calibration:
            # Emulated bridge from the real event to the capture-only gain.
            cpu.mem_write(CAPTURE_GAIN, pack("<H", calibration[packet[2]] + 1))
        return_from_boundary(cpu, address, size, data)

    # Leave control dispatch and its state updates running. Stub the two I/O boundaries.
    cpu.hook_add(UC_HOOK_CODE, observe_uart, begin=0xc7a2, end=0xc7a2)
    cpu.hook_add(UC_HOOK_CODE, return_from_boundary, begin=0xb50c, end=0xb50c)

    def panel_event(control, value):
        internal_messages.clear()
        cpu.reg_write(UC_ARM_REG_R0, int.from_bytes(bytes([0, control, 0, value]), "little"))
        call(cpu, 0x7780)
        call(cpu, 0x76d0)
        assert len(internal_messages) == 1
        return internal_messages[0]

    baseline = tick(cpu, PCM, BLOCK)
    gain_state = read(cpu, GAIN, 44)
    for position in range(128):
        assert panel_event(MASTER_CONTROL, position) == bytes([0xb6, 0x16, position])
        assert read(cpu, GAIN, 44) == gain_state, position
        assert tick(cpu, PCM, BLOCK) == baseline, position
    assert panel_event(1, 61) == bytes([0xb6, 0x17, 61])
    assert read(cpu, MODE, 1) == b"\0"
    print("All 128 Standalone Master events emitted the matching B6 16 value over the internal UART path.")
    print("The same events did not change the MCU gain or its local PCM output for identical input.")
    print("Crossfader used B6 17, a separate control. Physical scan and receiving board were not simulated.")

    # These gains are synthetic test inputs. The real Master response still needs measurement.
    reference = unpack("<16i", baseline)
    cpu.mem_write(USB, b"\1")
    for request in ((0, None), (0, 0), (32, 2048), (64, 4096), (96, 6144), (127, 8192), (127, 8193)):
        position, gain = request
        calibration.clear()
        if gain is not None:
            calibration[position] = gain
        message = panel_event(MASTER_CONTROL, position)
        assert message == bytes([0xb6, 0x16, position])
        control = pack("<H", 0 if gain is None else gain + 1)
        assert panel_event(1, position) == bytes([0xb6, 0x17, position])
        assert read(cpu, CAPTURE_GAIN, 2) == control
        stream(cpu, 0)
        assert tick(cpu, CALLBACK) == baseline
        stream(cpu, 1)
        playback = read(cpu, PLAY_QUEUE, 8), read(cpu, PLAY_STORAGE, 256)
        actual = None
        for _ in range(25):
            assert tick(cpu, CALLBACK) == baseline
            actual = pop_packet(cpu)
            if actual is not None:
                break
        assert actual is not None
        assert (read(cpu, PLAY_QUEUE, 8), read(cpu, PLAY_STORAGE, 256)) == playback
        coefficient = gain if gain is not None and gain <= 8192 else 8192
        scaled = pack("<16i", *(sample * coefficient >> 13 for sample in reference))
        expected = stereo(scaled)
        assert actual == (expected * 12)[:len(actual)], request
    print("Optional capture-only gain passed with synthetic mute, partial gain and unity. Local PCM was unchanged.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vsb", type=Path)
    args = parser.parse_args()
    image = args.vsb.read_bytes()
    assert sha256(image).hexdigest() == VSB_SHA
    test_master(image[256:])
