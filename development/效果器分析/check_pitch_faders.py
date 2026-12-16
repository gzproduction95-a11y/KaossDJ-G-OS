"""Feed simulated ADC positions to stock 1.06 and check standalone Pitch messages."""

from pathlib import Path
import struct
import sys

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "standalone-usb-recording"))

from check_master import CONTROL_ACTIVE, MODE
from check_recording import call, fixture, read, return_from_boundary


def main():
    app = (ROOT / "official/KaossDJ_v0106.vsb").read_bytes()[256:]
    calibration = app[0xFD64 - 0x5000:0xFD64 - 0x5000 + 128]
    channels = app[0xFC0C - 0x5000:0xFC0C - 0x5000 + 30]
    assert calibration[3 * 8 + 6] == 0x22 and calibration[4 * 8 + 6] == 0x51
    cpu = fixture(app, None)
    cpu.mem_write(0x2000285C, calibration)
    cpu.mem_map(0x1000000, 0x1000)
    cpu.mem_write(0x1000024, struct.pack("<I", 0x1000100))
    cpu.mem_write(0x1000100, struct.pack("<5I", 0x1000201, 0, 0, 0x1000203, 0x1000205))
    cpu.mem_write(0x1000200, b"\x70\x47" * 3)
    analog = {3: 2048, 4: 2048}
    messages = []
    events = {}

    def ready(cpu, *args):
        cpu.reg_write(UC_ARM_REG_R0, 1)
        return_from_boundary(cpu, *args)

    def samples(cpu, *args):
        sequencer = cpu.reg_read(UC_ARM_REG_R1)
        dest = cpu.reg_read(UC_ARM_REG_R2)
        offset = read(cpu, 0x20004369, 1)[0] // 2 * 5
        values = [analog.get(channel, 2048) for channel in channels[offset:offset + 5]]
        words = [0, values[3], 0, values[4]] if sequencer else [0, values[0], 0, values[1], 0, values[2]]
        cpu.mem_write(dest, struct.pack(f"<{len(words)}I", *words))
        return_from_boundary(cpu, *args)

    def transmit(cpu, *args):
        address = cpu.reg_read(UC_ARM_REG_R0)
        length = cpu.reg_read(UC_ARM_REG_R1)
        packet = read(cpu, address, length)
        if packet[1:2] == b"\x19":
            messages.append(packet)
        return_from_boundary(cpu, *args)

    def capture_event(cpu, *_):
        value = cpu.reg_read(UC_ARM_REG_R0)
        control = (value >> 8) & 255
        if control in (0x22, 0x51):
            events[control] = value >> 24

    hooks = (
        (0x1000200, samples), (0x1000202, ready), (0x1000204, return_from_boundary),
        (0xC7A2, transmit), (0xB50C, return_from_boundary), (0x7780, capture_event),
    )
    for address, handler in hooks:
        cpu.hook_add(UC_HOOK_CODE, handler, begin=address, end=address)
    call(cpu, 0x77B8)
    cpu.mem_write(CONTROL_ACTIVE, b"\1")

    def scan():
        events.clear()
        messages.clear()
        for step in range(12):
            cpu.mem_write(0x20004368, bytes([2, step]))
            cpu.reg_write(UC_ARM_REG_R0, 1)
            call(cpu, 0xBA2C)
            call(cpu, 0x76D0)
        assert read(cpu, MODE, 1) == b"\0"

    scan()  # Prime the change detectors with both faders centered.
    positions = (128, 1024, 2048, 3072, 3968)
    for side, channel, control, status in (("left", 3, 0x22, 0xB7), ("right", 4, 0x51, 0xB8)):
        results = []
        for raw in positions:
            analog[channel] = raw
            scan()
            assert set(events) == {control}, (side, raw, events)
            value = events[control]
            assert messages == [bytes([status, 0x19, value])], messages
            results.append(value)
        assert results == [4, 34, 64, 93, 123], results
        print(f"{side}: ADC {positions} → values {results}, UART {status:02X} 19 value")


if __name__ == "__main__":
    main()
