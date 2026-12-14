"""Measure which individual SSI RX DMA bits reach factory PCM on each of the four lanes."""

import struct
from hashlib import sha256
from pathlib import Path

from check_dma_capture import DMA_BANKS, ISR, dma_fixture, ssi_words
from check_recording import STATE, VSB_SHA, call, read

STOCK = Path(__file__).resolve().parents[1] / "official/KaossDJ_v0106.vsb"
SAMPLES = (0x13579B, -0x234568, 0x345675, -0x456782)


def measure():
    raw = STOCK.read_bytes()
    assert sha256(raw).hexdigest() == VSB_SHA
    cpu, complete, decoded = dma_fixture(raw[256:], None)
    channel, rx2, rx0, _, _ = DMA_BANKS[0]
    complete.add(channel)
    baseline = [ssi_words(SAMPLES[i:i+2] * 4) for i in (0, 2)]

    def run(bank, mask, lane):
        banks = [bytearray(data) for data in baseline]
        index = (lane % 2) * 4
        word, = struct.unpack_from("<I", banks[bank], index)
        struct.pack_into("<I", banks[bank], index, word ^ mask)
        for offset, value in zip((rx2, rx0), banks):
            cpu.mem_write(STATE + offset, bytes(value))
            assert read(cpu, STATE + offset, 32) == value
        call(cpu, ISR)
        return decoded[-1]

    expected = tuple(v << 8 for v in SAMPLES) * 4
    assert run(0, 0, 0) == expected
    for lane in range(4):
        ignored, tags, data = [], [], []
        for bit in range(32):
            result = run(lane // 2, 1 << bit, lane)
            output = result[lane]
            if result == expected:
                ignored.append(bit)
            elif output == 0:
                tags.append(bit)
            else:
                data.append(bit)
                audio_bit = 22 + bit if bit < 10 else bit - 8
                assert (output ^ expected[lane]) & 0xffffffff == 1 << audio_bit
            # Non-target frames carry intact PCM. Left/right tags are checked by stock.
            assert result[4:] == expected[4:]
        assert ignored == [10, 11, 12, 13]
        assert tags == [14, 15, 30, 31]
        assert len(data) == 24
        # Encode every nibble and retain it in the DMA readback while stock returns identical PCM.
        for nibble in range(16):
            assert run(lane // 2, nibble << 10, lane) == expected
    print("4 lanes x 32 one-bit changes: 24 audio, 4 framing, 4 discarded bits per sample.")
    print("4 lanes x all 16 spare-nibble values remain in modeled DMA; factory PCM stays bit-identical.")
    print("CPLD/DSP-to-SSI transport is outside this test.")


if __name__ == "__main__":
    measure()
