"""Exercise the first-stage Thumb callback with stock 1.06 code and synthetic PCM."""
import argparse
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack_from
from subprocess import run
import sys
from tempfile import TemporaryDirectory

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R4, UC_ARM_REG_SP

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "offline-audit"))
from audio_probe import (BLOCK, GAIN, INPUT, OUTPUT, PLAY_QUEUE, PLAY_STORAGE, RAM, STACK,
                         RECORD_QUEUE, RECORD_STORAGE, STATE, call, machine, read)
from capture_profile import capture_configuration, descriptors, record_alternate

CALLBACK = RAM + 0x6100  # Emulator RAM. No placement in the application image.
USB = RAM + 0x400
RING_SLOT_BYTES = 294
PACKET_READ_INDEX = USB + 8
PACKET_WRITE_INDEX = USB + 12
USB_BUFFER = USB + 26
USB_SETUP = RAM + 0x2698
RATE_REQUEST = RAM + 0x2acf
MODE = RAM + 0xe70
VSB_SHA = "a15e48a3926e47bcb90dae2f6b2657a8adde3b102c687e0efabbba115156a2e5"


def assemble(source="record_callback.S", defines=()):
    with TemporaryDirectory() as temp:
        obj = Path(temp) / "callback.o"
        run(["clang", "--target=armv7em-none-eabi", "-mthumb", "-c",
             *(f"-D{name}" for name in defines), str(HERE / source), "-o", str(obj)], check=True)
        elf = obj.read_bytes()
    assert elf[:7] == b"\x7fELF\x01\x01\x01" and unpack_from("<H", elf, 18)[0] == 40
    offset = unpack_from("<I", elf, 32)[0]
    size, count, string_index = unpack_from("<HHH", elf, 46)
    sections = [unpack_from("<10I", elf, offset + size * i) for i in range(count)]
    strings = sections[string_index][4]
    index, section = next((i, section) for i, section in enumerate(sections)
                          if elf.startswith(b".text\0", strings + section[0]))
    assert not any(s[1] in (4, 9) and s[7] == index for s in sections), "Unresolved code relocation"
    return elf[section[4]:section[4] + section[5]]


def fixture(firmware, callback):
    cpu = machine(firmware)
    cpu.mem_write(GAIN + 2, pack("<hh", 4096, 2048))
    cpu.mem_write(PLAY_STORAGE, bytes([0xbc]) * 256)
    if callback:
        cpu.mem_write(CALLBACK, callback)
    return cpu


def tick(cpu, entry, pcm=BLOCK):
    cpu.mem_write(INPUT, pcm)
    call(cpu, entry)
    return read(cpu, OUTPUT, len(pcm))


def return_from_boundary(cpu, _address, _size, _data):
    cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))


def setup_interface(cpu, request):
    # Execute the stock interface-2 handler. Replace only endpoint operations.
    cpu.mem_write(USB_SETUP, request)
    usb_boundary = (0xe290, 0xe244, 0xe21c, 0x8c24, 0x8c66)
    hooks = [cpu.hook_add(UC_HOOK_CODE, return_from_boundary, begin=address, end=address)
             for address in usb_boundary]
    try:
        call(cpu, 0xa972)
    finally:
        for hook in hooks:
            cpu.hook_del(hook)


def stream(cpu, alternate):
    request = record_alternate(pack("<BBHHH", 1, 11, alternate, 1, 0))
    assert request is not None
    setup_interface(cpu, request)
    assert read(cpu, STATE + 9, 1) == bytes([bool(alternate)])
    assert read(cpu, MODE, 1) == b"\0"
    assert read(cpu, RATE_REQUEST, 1) == b"\0"


def test_profile(firmware):
    blob = capture_configuration(firmware)
    config, control, header, source, sink, inactive, active, stream_link, pcm, endpoint, endpoint_extra = descriptors(blob)
    assert config[1] == 2 and config[4] == 2 and int.from_bytes(config[2:4], "little") == len(blob)
    assert control[2:7] == bytes([0, 0, 0, 1, 1])
    assert header[3:5] == b"\x00\x01" and header[-2:] == b"\x01\x01"
    assert int.from_bytes(header[5:7], "little") == len(header) + len(source) + len(sink)
    assert source[7] == 2 and sink[7] == source[3] and stream_link[3] == sink[3]
    assert inactive[2:7] == bytes([1, 0, 0, 1, 2]) and active[2:7] == bytes([1, 1, 1, 1, 2])
    assert pcm[4:] == b"\x02\x03\x18\x01\x44\xac\x00"
    assert endpoint[1:4] == b"\x05\x83\x05" and endpoint_extra[1] == 0x25
    assert record_alternate(pack("<BBHHH", 1, 11, 2, 1, 0)) is None
    assert record_alternate(pack("<BBHHH", 1, 11, 1, 2, 0)) is None
    print("Candidate UAC1 configuration: an input-only device with stereo 24-bit 44.1 kHz audio and endpoint 0x83.")


def test_startup_gate(firmware):
    for select_bit, bypass, expected in (
        (0, False, []),
        (8, False, [0xda58, 0xda64]),
        (0, True, [0xda58, 0xda64]),
    ):
        cpu = fixture(firmware, None)
        cpu.mem_map(0x1000000, 0x1000)  # Synthetic ROM API table.
        api = RAM + 0x6400
        pin_config = RAM + 0x6480
        cpu.mem_write(0x1000020, pack("<I", api))
        cpu.mem_write(api + 0x70, pack("<I", pin_config | 1))
        cpu.mem_write(pin_config, b"\x70\x47")
        cpu.mem_write(RAM + 0x2b28, pack("<I", select_bit))
        cpu.reg_write(UC_ARM_REG_R4, 0x1000020)
        cpu.reg_write(UC_ARM_REG_SP, STACK)
        calls = []

        def trace(cpu, address, size, data):
            calls.append(address)
            return_from_boundary(cpu, address, size, data)

        for address in (0xda58, 0xda64):
            cpu.hook_add(UC_HOOK_CODE, trace, begin=address, end=address)
        if bypass:
            # Force only the branch decision in the emulator. No stock bytes changed.
            def take_usb_path(cpu, _address, _size, _data):
                cpu.reg_write(UC_ARM_REG_R0, 1)
            cpu.hook_add(UC_HOOK_CODE, take_usb_path, begin=0xca0a, end=0xca0a)
        cpu.emu_start(0xca05, 0xca22, timeout=1_000_000, count=500)
        assert cpu.reg_read(UC_ARM_REG_PC) == 0xca22 and calls == expected
        assert read(cpu, MODE, 1) == b"\0"
    print("USB startup calls can be reached at the branch with the Standalone UI mode byte unchanged (USB initialization stubbed).")


def test_control_polling(firmware):
    for audio_state, board_flag, expected in (
        (0, 0, 0),
        (1, 0, 0),
        (0, 1, 0),
        (1, 1, 1),
    ):
        cpu = fixture(firmware, None)
        cpu.mem_write(RAM + 0x2acc, bytes([audio_state]))
        cpu.mem_write(RAM + 0xe7b, bytes([board_flag]))
        call(cpu, 0xc09a)
        assert cpu.reg_read(UC_ARM_REG_R0) == expected
        assert read(cpu, RAM + 0x2acd, 1) == bytes([expected])
        assert read(cpu, MODE, 1) == b"\0"
    print("Normal-mode USB control polling requires both stock startup status fields before its latch opens.")


def packet_index(cpu, address):
    return unpack_from("<H", read(cpu, address, 2))[0]


def pop_packet(cpu):
    slot = packet_index(cpu, PACKET_READ_INDEX)
    if slot == packet_index(cpu, PACKET_WRITE_INDEX):
        return None
    call(cpu, 0xcf6a)
    length = cpu.reg_read(UC_ARM_REG_R0)
    data = read(cpu, USB_BUFFER + slot * RING_SLOT_BYTES, length)
    call(cpu, 0xceac)
    return data


def stereo(pcm, pair=0):
    return b"".join(pcm[frame + pair * 8 + channel + 1:frame + pair * 8 + channel + 4]
                    for frame in range(0, len(pcm), 16) for channel in (0, 4))


def test(firmware, callback):
    entry = CALLBACK if callback else 0x8100
    baseline = fixture(firmware, None)
    analog = tick(baseline, 0x8100)
    expected = stereo(analog)
    assert expected != stereo(BLOCK)
    cpu = fixture(firmware, callback)
    play = read(cpu, PLAY_QUEUE, 8), read(cpu, PLAY_STORAGE, 256)
    assert tick(cpu, entry) == analog
    assert read(cpu, RECORD_QUEUE + 2, 1) == b"\0"
    cpu.mem_write(USB, b"\1")
    assert tick(cpu, entry) == analog
    assert read(cpu, RECORD_QUEUE + 2, 1) == b"\0"
    stream(cpu, 1)
    assert tick(cpu, entry) == analog
    assert read(cpu, RECORD_STORAGE, len(analog)) == analog, "Active USB recording did not queue the post-gain block"
    packets = []
    for _ in range(150):
        assert tick(cpu, entry) == analog
        data = pop_packet(cpu)
        if data is not None:
            packets.append(data)
        if len(packets) == 10:
            break
    assert [len(p) // 6 for p in packets] == [45] + [44] * 9
    actual = b"".join(packets)
    assert actual == (expected * 111)[:len(actual)]
    assert (read(cpu, PLAY_QUEUE, 8), read(cpu, PLAY_STORAGE, 256)) == play
    print("44.1 kHz: stock USB encoder produced ten contiguous stereo packets (441 frames).")
    print("Local output stayed byte-identical with a closed or open capture stream. Playback ring was untouched.")

    # Leave old frames and a partial packet, then restart with different input.
    assert tick(cpu, entry) == analog
    stream(cpu, 0)
    assert tick(cpu, entry) == analog
    assert read(cpu, RECORD_QUEUE, 4) == bytes([0, 0, 0, 127])
    assert read(cpu, STATE + 5, 1) == read(cpu, STATE + 13, 1) == b"\0"
    different = pack("<16i", *([0x50000000, -0x40000000, 0x30000000, -0x20000000] * 4))
    different_out = tick(baseline, 0x8100, different)
    stream(cpu, 1)
    for _ in range(25):
        assert tick(cpu, entry, different) == different_out
        result = pop_packet(cpu)
        if result is not None:
            assert result == (stereo(different_out) * 12)[:len(result)]
            break
    else:
        raise AssertionError("Restart did not produce a packet")
    print("Stop and restart discarded the old software capture frames.")

    # Force a full PCM ring and a pending USB packet to prevent draining.
    cpu.mem_write(RECORD_QUEUE, bytes([127, 0, 127, 127]))
    cpu.mem_write(STATE + 5, b"\0")
    cpu.mem_write(PACKET_WRITE_INDEX, pack("<H", (packet_index(cpu, PACKET_READ_INDEX) + 1) % 3))
    before = read(cpu, RECORD_STORAGE, 0x800)
    assert tick(cpu, entry) == analog
    assert read(cpu, RECORD_STORAGE, 0x800) == before
    assert read(cpu, RECORD_QUEUE + 2, 1) == b"\x7f"
    assert (read(cpu, PLAY_QUEUE, 8), read(cpu, PLAY_STORAGE, 256)) == play
    cpu.mem_write(USB, b"\0")
    assert tick(cpu, entry) == analog
    assert read(cpu, RECORD_QUEUE + 2, 1) == b"\0"
    print("Full capture ring dropped new frames while local playback continued. Loss of USB readiness flushed the capture queue.")
    setup_interface(cpu, pack("<BBHHH", 1, 11, 2, 2, 0))
    assert read(cpu, RATE_REQUEST, 1) == b"\1"
    print("Stock SET_INTERFACE accepts 48 kHz and changes the shared rate request. Standalone needs a separate fixed-rate profile.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vsb", type=Path)
    parser.add_argument("--stock-callback", action="store_true", help="Run the baseline expected to fail USB recording")
    args = parser.parse_args()
    vsb = args.vsb.read_bytes()
    assert sha256(vsb).hexdigest() == VSB_SHA
    test_profile(vsb[256:])
    test(vsb[256:], None if args.stock_callback else assemble())
    test_startup_gate(vsb[256:])
    test_control_polling(vsb[256:])
