"""Check the factory serial return paths without assuming a connection to the DAC."""

import argparse
from hashlib import sha256
from pathlib import Path
from struct import pack

from check_dma_capture import DMA_BANKS, ISR, dma_fixture, ssi_words
from check_recording import GAIN, PLAY_QUEUE, PLAY_STORAGE, RECORD_STORAGE, STATE, VSB_SHA, call, read

DECK_A = (0x13579b, -0x254321) * 4
DECK_B = (0x357913, -0x475321) * 4
MIX_PROBE = (0x103050, -0x204060) * 4
USB_PLAYBACK = (0x121500, -0x131600, 0x141700, -0x151800)


def transmit_words(samples):
    # Unlike the 24-bit RX encoding, 0x7cce uses the high 28 bits of the PCM
    # accumulator for TX. These inputs have 24 significant bits at unity gain.
    words = []
    for index, sample in enumerate(samples):
        value = (sample << 4) & 0x0fffffff
        side = (index % 2) << 14
        words.extend((side | (value >> 14), 0x8000 | side | (value & 0x3fff)))
    return pack("<16H", *words)


def return_banks(stock, ssi2_rx, ssi0_rx, *, controller=False, playback=USB_PLAYBACK):
    cpu, completed, _ = dma_fixture(stock, None)
    cpu.mem_write(GAIN + 2, pack("<hh", 8192, 8192))
    if controller:
        cpu.mem_write(STATE + 0x24, pack("<I", 0x80f1))
        if playback is not None:
            cpu.mem_write(PLAY_STORAGE, pack("<16i", *(sample << 8 for sample in playback * 4)))
            cpu.mem_write(PLAY_QUEUE, pack("<4BI", 4, 0, 4, 127, PLAY_STORAGE))
    # The ISR packs the previous callback's output before invoking the next one.
    for channel, rx2, rx0, tx0, tx2 in DMA_BANKS:
        cpu.mem_write(STATE + rx2, ssi_words(ssi2_rx))
        cpu.mem_write(STATE + rx0, ssi_words(ssi0_rx))
        completed.clear()
        completed.add(channel)
        call(cpu, ISR)
    if controller:
        samples = []
        for i in range(0, len(ssi2_rx), 2):
            samples.extend(ssi2_rx[i:i + 2])
            samples.extend(ssi0_rx[i:i + 2])
        expected = pack("<16i", *(sample << 8 for sample in samples))
        assert read(cpu, RECORD_STORAGE, len(expected)) == expected
    return read(cpu, STATE + tx0, 32), read(cpu, STATE + tx2, 32)


def test(stock):
    original = return_banks(stock, DECK_A, DECK_B)
    assert original == (transmit_words(DECK_A), transmit_words(DECK_B))
    assert return_banks(stock, MIX_PROBE, DECK_B) == (transmit_words(MIX_PROBE), original[1])
    assert return_banks(stock, DECK_A, MIX_PROBE) == (original[0], transmit_words(MIX_PROBE))

    capture_a = return_banks(stock, DECK_A, DECK_B, controller=True)
    capture_mix = return_banks(stock, MIX_PROBE, DECK_B, controller=True)
    assert capture_a == capture_mix == (transmit_words(USB_PLAYBACK[:2] * 4),
                                       transmit_words(USB_PLAYBACK[2:] * 4))
    silent = transmit_words((0,) * 8)
    assert return_banks(stock, DECK_A, DECK_B, controller=True, playback=None) == (silent, silent)

    assert ssi_words(DECK_A)[:4] == b"\x4d\x00\x9b\x97"
    assert original[0][:4] == b"\xd5\x04\xb0\xb9"
    print("Factory Standalone: SSI2 RX -> SSI0 TX, SSI0 RX -> SSI2 TX.")
    print("Sample 0x13579b: RX words 004d 979b, TX words 04d5 b9b0.")
    print("A synthetic mix substituted on either RX also replaced that deck's corresponding TX data.")
    print("Factory Controller: the same RX substitution did not change either TX, sourced from USB playback.")
    print("With no USB playback, Controller queued both nonzero input pairs for recording and sent silence on both TX.")
    print("Test boundaries are the DMA banks. The audio-side chip, DAC, and analog paths are not modeled.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vsb", type=Path)
    args = parser.parse_args()
    image = args.vsb.read_bytes()
    assert sha256(image).hexdigest() == VSB_SHA
    test(image[256:])
