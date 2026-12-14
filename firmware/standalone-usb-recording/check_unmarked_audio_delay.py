"""Measure the board's round trip from stock PCM alone, using overlapping read-only snapshots."""
import argparse
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack
from tempfile import TemporaryDirectory
from unittest import TestCase

from calibration_route import Block, Route, Unknown, locate
from check_dma_capture import DMA_BANKS, ISR, dma_fixture, ssi_words
from check_recording import GAIN, STATE, assemble as assemble_thumb, call, read
from check_ssi_tx_adc_anchor import FRAMES, STOCK, VSB_SHA, adc_samples, assemble_dsp, board, observe, signed24
from check_ssi_tx_tag import decode

CONTEXT = 0x20006700  # Test-only RAM. Board-side reservation and USB reader are separate.


def unmarked_wire(rom, origin, upstream, source_lanes, signs, audio, *, enabled=True):
    observer = assemble_thumb("stock_audio_snapshot.S",
                              (f"SNAPSHOT_CONTEXT={CONTEXT:#x}", "SNAPSHOT_ORIGINAL=0x8101"))
    original, candidate = (dma_fixture(rom, callback) for callback in (None, observer))
    cpu = candidate[0]
    canary = bytes([0xd5]) * 8
    cpu.mem_write(CONTEXT-8, canary + pack("<3I", int(enabled),0,0) + bytes([0xbc])*(3*68) + canary)
    for dev, _, _ in (original,candidate):
        dev.mem_write(GAIN+2, pack("<hh",6001,8191))
    result = []
    for block in range(FRAMES//4):
        channel, rx2,rx0,tx0,tx2 = DMA_BANKS[block % 2]
        samples = [audio(origin+i-upstream) for i in range(block*4, block*4+4)]
        for dev, completed, _ in (original,candidate):
            completed.clear()
            completed.add(channel)
            dev.mem_write(STATE+rx2,ssi_words(signs[ch]*f[source_lanes[ch]] for f in samples for ch in (0,1)))
            dev.mem_write(STATE+rx0,ssi_words(v for f in samples for v in f[:2]))
            call(dev,ISR)
        pairs = []
        for addr in (tx0,tx2):
            wire = read(cpu, STATE+addr, 32)
            assert wire == read(original[0], STATE+addr, 32)
            pairs.append(decode(wire))
        result.extend(pairs[0][i:i+2] + pairs[1][i:i+2] for i in range(0,8,2))
    assert read(cpu, CONTEXT-8, 8) == read(cpu, CONTEXT+12+3*68, 8) == canary
    count, = unpack("<I", read(cpu, CONTEXT+4, 4))
    assert count == (3 if enabled else 0)
    snapshots = []
    for index in range(count):
        record = unpack("<17I",read(cpu, CONTEXT+12+68*index, 68))
        def stereo(words):
            return tuple(tuple(signed24(word >> 8) for word in words[ch::2]) for ch in (0,1))
        snapshots.append(Block(record[0], stereo(record[1:9]), stereo(record[9:])))
    return result, snapshots


def check(sim, asm):
    firmware = STOCK.read_bytes()
    assert sha256(firmware).hexdigest() == VSB_SHA
    block_ids = tuple(range(43210, 43210 + FRAMES//4))
    source_lanes, signs, wiring = (3,2), (-1,1), (2,3,1,0)
    def capture(origin, downstream, upstream, audio=adc_samples):
        tx, samples = unmarked_wire(firmware[256:],origin,upstream,source_lanes,signs,audio)
        returned = board(tx, origin, downstream, wiring, truncate=True)
        history, received = observe(sim, asm, audio, returned)
        to_signed = [tuple(signed24(x >> 8) for x in row) for row in received]
        return history, to_signed, samples

    case = TestCase()
    assert not unmarked_wire(firmware[256:],0,0,source_lanes,signs,adc_samples,enabled=False)[1]
    for origin, downstream, upstream in ((0,13,0), (4,9,0), (-11,17,5)):
        adc, returned, observed = capture(origin, downstream, upstream)
        expected = tuple(Route(source_lanes[ch], signs[ch], wiring.index(ch), 1,
                               upstream + 4 + downstream) for ch in (0,1))
        assert locate(adc, returned, block_ids, observed) == expected
        # The sign of the return relative to the MCU output can be measured
        # independently of the input sign and the chosen gain.
        inverted = [tuple(-x for x in frame) for frame in returned]
        found = locate(adc, inverted, block_ids, observed)
        assert all(path.return_sign == -1 for path in found)
        print(f"Dry PCM only, MCU origin {origin:+d}: recovered {expected[0].frames} frames, ADC {source_lanes}.")
    for signal in (lambda _: (0,0,0,0), lambda t: adc_samples(t % 16)):
        adc, returned, observed = capture(0,13,0,signal)
        with case.assertRaises(Unknown):
            locate(adc, returned, block_ids, observed)
    adc, returned, observed = capture(0,13,0)
    for histories in ((adc, returned, block_ids[:10]+block_ids[11:], observed),
                      (adc, returned[:130]+returned[134:]+[(0,0,0,0)]*4, block_ids, observed),
                      (adc, returned, block_ids, observed[:1]),
                      (adc, returned, block_ids, list(reversed(observed))),
                      (adc, [f[:2]*2 for f in returned], block_ids, observed)):
        with case.assertRaises(Unknown):
            locate(*histories)
    print("Silence, repeated sound, missing blocks, duplicate lanes and inconsistent observations were rejected.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sim", required=True)
    p.add_argument("--assembler", required=True)
    p.add_argument("--objcopy", required=True)
    args = p.parse_args()
    with TemporaryDirectory(prefix="kdj-unmarked-delay-") as temp:
        def asm(source):
            return assemble_dsp(source, args.assembler, args.objcopy, Path(temp))
        check(args.sim, asm)
