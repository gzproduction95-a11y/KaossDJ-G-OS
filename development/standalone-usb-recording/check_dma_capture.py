"""Run the stock audio ISR with synthetic SSI receive banks and a minimal DMA model."""

import argparse
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0

from check_recording import (
    CALLBACK, INPUT, OUTPUT, PLAY_QUEUE, PLAY_STORAGE, RAM, STATE, USB,
    VSB_SHA, assemble, call, fixture, pop_packet, read, stereo, stream,
)

ISR = 0x8538
DMA_MODE_API = RAM + 0x6400
DMA_MODE_ENTRY = RAM + 0x6480
DMA_BANKS = ((0x2000d, 0xac, 0x6c, 0xcc, 0x10c),
             (0x2002d, 0x8c, 0x4c, 0xec, 0x12c))


def dma_fixture(firmware, callback):
    cpu = fixture(firmware, callback)
    cpu.mem_map(0x01000000, 0x1000)
    cpu.mem_map(0x4000a000, 0x1000)  # Interrupt status and clear register storage.
    cpu.mem_map(0x400ff000, 0x1000)  # Channel enable register storage.
    cpu.mem_write(0x01000054, pack("<I", DMA_MODE_API))
    cpu.mem_write(DMA_MODE_API + 0x40, pack("<I", DMA_MODE_ENTRY | 1))
    cpu.mem_write(DMA_MODE_ENTRY, b"\x70\x47")  # bx lr
    cpu.mem_write(STATE + 0x24, pack("<I", (CALLBACK if callback else 0x8100) | 1))
    completed = set()
    decoded_blocks = []

    def mode_get(cpu, _address, _size, _data):
        channel = cpu.reg_read(UC_ARM_REG_R0)
        assert channel in (0x2000d, 0x2002d, 0x2000c, 0x2002c), hex(channel)
        cpu.reg_write(UC_ARM_REG_R0, 0 if channel in completed else 3)

    def capture_before_callback(cpu, _address, _size, _data):
        # The stock callback applies gain to the input block in place.
        decoded_blocks.append(unpack("<16i", read(cpu, INPUT, 64)))

    cpu.hook_add(UC_HOOK_CODE, mode_get, begin=DMA_MODE_ENTRY, end=DMA_MODE_ENTRY)
    cpu.hook_add(UC_HOOK_CODE, capture_before_callback, begin=0x861c, end=0x861c)
    return cpu, completed, decoded_blocks


def ssi_words(samples):
    words = []
    for index, sample in enumerate(samples):
        value = sample & 0xffffff
        right = index % 2
        words.extend(((right << 14) | (value >> 14),
                      0x8000 | (right << 14) | (value & 0x3fff)))
    return pack("<16H", *words)


def test(firmware, callback):
    stock = dma_fixture(firmware, None)
    candidate = dma_fixture(firmware, callback)
    baseline = stock[0]
    cpu, _, decoded_blocks = candidate
    cpu.mem_write(USB, b"\1")
    stream(cpu, 1)
    playback = read(cpu, PLAY_QUEUE, 8), read(cpu, PLAY_STORAGE, 256)
    call(cpu, ISR)
    assert not decoded_blocks
    assert pop_packet(cpu) is None

    packets = []
    expected = bytearray()
    for tick in range(150):
        channel, rx_ssi2, rx_ssi0, tx_ssi2, tx_ssi0 = DMA_BANKS[tick % 2]
        frames = [(0x123456 + n, -0x234567 - n, 0x345678 + n, -0x456789 - n)
                  for n in range(tick * 4, tick * 4 + 4)]
        ssi2 = ssi_words(sample for frame in frames for sample in frame[:2])
        ssi0 = ssi_words(sample for frame in frames for sample in frame[2:])
        input_pcm = tuple(sample << 8 for frame in frames for sample in frame)
        for machine, completed, decoded_blocks in (stock, candidate):
            machine.mem_write(STATE + rx_ssi2, ssi2)
            machine.mem_write(STATE + rx_ssi0, ssi0)
            completed.clear()
            completed.add(channel)
            call(machine, ISR)
            assert len(decoded_blocks) == tick + 1
            assert decoded_blocks[-1] == input_pcm
        for offset in (tx_ssi2, tx_ssi0):
            assert read(cpu, STATE + offset, 32) == read(baseline, STATE + offset, 32)
        expected.extend(stereo(read(baseline, OUTPUT, 64)))
        packet = pop_packet(cpu)
        if packet is not None:
            packets.append(packet)
        if len(packets) == 10:
            break

    assert len(packets) == 10, f"Expected 10 capture packets, got {len(packets)}"
    assert [len(p) // 6 for p in packets] == [45] + [44] * 9
    actual = b"".join(packets)
    assert actual == expected[:len(actual)]
    assert (read(cpu, PLAY_QUEUE, 8), read(cpu, PLAY_STORAGE, 256)) == playback
    print("Stock ISR decoded both synthetic SSI banks and dispatched through the callback slot.")
    print("10 consecutive USB software packets matched the first two stock output slots (441 stereo frames).")
    print("Both local SSI transmit banks were identical to stock. USB playback buffers were untouched.")
    print("Synthetic boundaries: SSI receive data, DMA completion, and USB host/endpoint.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vsb", type=Path)
    parser.add_argument("--stock-callback", action="store_true", help="Run the baseline expected to fail USB recording")
    args = parser.parse_args()
    vsb = args.vsb.read_bytes()
    assert sha256(vsb).hexdigest() == VSB_SHA
    test(vsb[256:], None if args.stock_callback else assemble())
