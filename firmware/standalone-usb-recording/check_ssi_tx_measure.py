"""One opt-in dry-audio measurement; model board transport and run both factory CPU paths."""

import argparse
from dataclasses import dataclass
from hashlib import sha256, shake_256
from pathlib import Path
from secrets import token_bytes
from struct import pack, unpack
from tempfile import TemporaryDirectory

from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1

from check_dma_capture import DMA_BANKS, ISR, dma_fixture
from check_dsp_master_runtime import BLOCKS, fixture, source
from check_dsp_mix import DUMP, DUMP_SHA, run_elf
from check_dsp_trace_observer import OPTIONS, assemble as assemble_dsp
from check_recording import GAIN, INPUT, OUTPUT, STATE, VSB_SHA, assemble as assemble_thumb, call, read
from check_ssi_tx_tag import STOCK, decode

FRAMES = 4*BLOCKS
GUARD = 8
START = 32
LENGTH = 24
WRITER = 0x20006100
NIBBLES = 0x20006200


def pattern(nonce, sequence, lane):
    # A supervisor can precompute both nibble strings; neither audio CPU needs SHAKE.
    data = shake_256(b"KDJ-measure-v1" + nonce + pack("<IB", sequence, lane)).digest(LENGTH//2)
    return tuple(nibble for byte in data for nibble in (byte >> 4, byte & 15))


def adc_samples(i):
    def sample(ch):
        b = sha256(pack("<iB", i, ch)).digest()
        return int.from_bytes(b[:3], "little") // 4 - 0x200000
    return tuple(sample(ch) for ch in range(4))


def transmit(rom, nonce, sequence, permission):
    # Virtual completion registers, factory sample/gain math, candidate nibble
    # writer, then the real ISR's factory packer. No Master data enters this run.
    cpu, completed, _ = dma_fixture(rom, None)
    cpu.mem_write(WRITER, assemble_thumb("ssi_tx_measure.S"))
    tags = [pattern(nonce, sequence, lane) for lane in range(2)]
    output = []
    for block in range(BLOCKS):
        time = 4*block
        samples = [v << 8 for i in range(time, time+4) for v in adc_samples(i)]
        cpu.mem_write(INPUT, pack("<16i", *samples))
        cpu.mem_write(GAIN+2, pack("<hh", 6001, 8191))
        call(cpu, 0x8100)
        stock_pcm = unpack("<16I", read(cpu, OUTPUT, 64))
        window = permission and START-GUARD <= time < START+LENGTH+GUARD
        codes = [tags[ch][i-START] if START <= i < START+LENGTH and ch < 2 else 0
                 for i in range(time, time+4) for ch in range(4)]
        cpu.mem_write(NIBBLES, bytes(codes))
        cpu.reg_write(UC_ARM_REG_R0, OUTPUT)
        cpu.reg_write(UC_ARM_REG_R1, NIBBLES if window else 0)
        call(cpu, WRITER)
        actual = unpack("<16I", read(cpu, OUTPUT, 64))
        desired = tuple((x & ~0xF0) | (n << 4) for x,n in zip(stock_pcm,codes)) if window else stock_pcm
        assert actual == desired
        channel, _, _, tx0, tx2 = DMA_BANKS[block % 2]
        completed.clear()
        completed.add(channel)
        call(cpu, ISR)
        a = decode(read(cpu, STATE+tx0, 32))
        b = decode(read(cpu, STATE+tx2, 32))
        for j in range(0,8,2):
            frame = a[j:j+2] + b[j:j+2]
            assert tuple(v >> 4 for v in frame) == tuple(v >> 8 for v in stock_pcm[j*2:j*2+4])
            output.append(frame)
    return output


def channel(tx, wiring, delays, *, truncate=False):
    # A DSP receive slot can map to any MCU TX lane. A delay is in stereo frames.
    mask = 0xffffff00 if truncate else 0xffffffff
    return [tuple((tx[t-delays[k]][src] << 4) & mask if t >= delays[k] else 0
                  for k,src in enumerate(wiring)) for t in range(FRAMES)]


@dataclass(frozen=True)
class Observation:
    slots: tuple
    arrival_frames: tuple


class Window:
    def __init__(self, nonce, sequence, both_permit=True):
        self.expect = [pattern(nonce, sequence, lane) for lane in range(2)]
        self.pending = both_permit

    def inspect(self, rows, *, required_slots=None):
        if not self.pending:
            return None
        self.pending = False
        hits = []
        for expected in self.expect:
            needle = (0,)*GUARD + expected + (0,)*GUARD
            matches = []
            for k in range(4):
                values = tuple((row[k] >> 4) & 15 for row in rows)
                for t in range(len(values) - len(needle) + 1):
                    if values[t:t+len(needle)] == needle:
                        matches.append((k,t+GUARD))
            if len(matches) != 1:
                return None
            hits.append(matches[0])
        slots, times = zip(*hits)
        if slots[0] == slots[1] or (required_slots is not None and slots != required_slots):
            return None
        return Observation(slots, times)


def as_elf_data(rows):
    data = bytearray()
    for t in range(0, FRAMES, 4):
        for port in (0,1):
            for i in range(t,t+4):
                ch = 2*port
                dry = adc_samples(i)
                data += pack("<4I", rows[i][ch], (dry[ch] << 8) & 0xffffffff,
                             rows[i][ch+1], (dry[ch+1] << 8) & 0xffffffff)
    return data


def check(sim, asm, nonce):
    image = STOCK.read_bytes()
    assert sha256(image).hexdigest() == VSB_SHA
    raw = DUMP.read_bytes()
    assert sha256(raw).hexdigest() == DUMP_SHA
    factory, ext = source(raw)
    seq = 729
    baseline = transmit(image[256:], nonce, seq, False)
    mark = transmit(image[256:], nonce, seq, True)
    assert baseline[:START-GUARD] == mark[:START-GUARD]
    assert baseline[START+LENGTH+GUARD:] == mark[START+LENGTH+GUARD:]
    assert mark[START-GUARD:START+LENGTH+GUARD] != baseline[START-GUARD:START+LENGTH+GUARD]
    def audio(rows):
        elf = fixture(factory, ext, None, asm, as_elf_data(rows), 0, BLOCKS, 3, True, configured=False)
        return run_elf(sim, OPTIONS, elf, BLOCKS*192)
    cases = [((0,1,2,3), (0,0,0,0)), ((2,3,1,0), (3,8,17,17)), ((1,0,2,3),(11,4,5,7))]
    for wiring, delays in cases:
        stock = channel(baseline,wiring,delays)
        tagged = channel(mark,wiring,delays)
        target = tuple(wiring.index(lane) for lane in (0,1))
        times = tuple(START+delays[lane] for lane in target)
        window = Window(nonce,seq)
        assert window.inspect(tagged) == Observation(target,times)
        assert window.inspect(tagged) is None  # single use
        assert audio(stock) == audio(tagged)
        assert Window(nonce,seq).inspect(tagged, required_slots=(0,1)) == (Observation(target,times) if target==(0,1) else None)
        print(f"MCU A L/R observed in DSP slots {target}, receive frame indices {times}; stock local audio identical.")
    wiring, delays = cases[1]
    tagged, stock = channel(mark,wiring,delays), channel(baseline,wiring,delays)
    cut = channel(mark,wiring,delays,truncate=True)
    assert Window(nonce,seq).inspect(cut) is None
    assert audio(cut) == audio(stock)
    assert Window(nonce,seq,both_permit=False).inspect(tagged) is None
    assert Window(nonce,seq).inspect(stock) is None
    oldnonce = bytes([nonce[0]^128]) + nonce[1:]
    assert Window(oldnonce,seq).inspect(tagged) is None
    assert Window(nonce,seq+1).inspect(tagged) is None
    wrong = list(tagged)
    t = START+delays[3]+5
    wrong[t] = tuple(x ^ 0x20 if ch==3 else x for ch,x in enumerate(wrong[t]))
    assert Window(nonce,seq).inspect(wrong) is None
    duplicate = [tuple([r[3],*r[1:]]) for r in tagged]
    assert Window(nonce,seq).inspect(duplicate) is None
    print("Rejected truncated, unarmed, dry-only, wrong-session, stale-sequence, broken, duplicated and repeated observations.")
    # Shift the unknown transmitter timeline by 4 and shorten the propagation by 4.
    # The same receive marker is compatible with both cases.
    late = [(0,0,0,0)]*4 + mark[:-4]
    first = Window(nonce,seq).inspect(channel(mark,(0,1,2,3),(17,17,17,17)))
    second = Window(nonce,seq).inspect(channel(late,(0,1,2,3),(13,13,13,13)))
    assert first == second and first.arrival_frames == (START+17,)*2
    print("17-frame transit and a send 4 frames later with 13-frame transit yield the same arrival. Absolute delay is undetermined.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sim", required=True)
    p.add_argument("--assembler", required=True)
    p.add_argument("--objcopy", required=True)
    p.add_argument("--nonce", help="16 hex digits to reproduce an offline challenge")
    args = p.parse_args()
    nonce = bytes.fromhex(args.nonce) if args.nonce else token_bytes(8)
    if len(nonce) != 8:
        p.error("nonce must be 8 bytes")
    print("Measurement nonce:", nonce.hex())
    with TemporaryDirectory(prefix="kdj-tx-window-") as tmp:
        def asm(src):
            return assemble_dsp(src,args.assembler,args.objcopy,Path(tmp))
        check(args.sim, asm, nonce)
