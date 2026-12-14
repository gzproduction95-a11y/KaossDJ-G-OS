"""Bind two opt-in TX markers to the exact four factory MCU RX samples that produced their dry outputs."""

import argparse
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from secrets import token_bytes
from struct import pack, unpack
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zlib import crc32

from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1

from calibration_route import Unknown, correlate
from check_dma_capture import DMA_BANKS, ISR, dma_fixture, ssi_words
import check_dsp_master_runtime as runtime
from check_dsp_mix import DUMP, DUMP_SHA, ENTRY, HALT, call as dsp_call, constant, halfwords, make_elf, readout, run_elf
from check_dsp_trace_observer import OPTIONS, assemble as assemble_dsp
from check_dsp_trace_rx import SOURCE as RX_SAMPLER, store_word
from check_recording import GAIN, OUTPUT, STATE, VSB_SHA, assemble as assemble_thumb, call, read
from check_ssi_tx_measure import GUARD, LENGTH, NIBBLES, WRITER, Window, adc_samples, pattern
from check_ssi_tx_tag import STOCK, decode

FRAMES = 320
STARTS = (64,192)                     # MCU-local test launch frames only
BASE_SEQUENCE = 729
PAYLOAD = 32                         # four signed 24-bit values plus CRC32 = 32 nibbles/lane
END_GUARD = 8
OBJECT, DESCRIPTOR, STORED = 0x400000, 0x401000, 0x410000
PORT0, PORT1, SAMPLE = 0x500000, 0x510000, 0x520000


def signed24(payload):
    return ((payload & 0xffffff) ^ 0x800000)-0x800000


def encode(nonce, sequence, lane, values):
    body = b"".join(v.to_bytes(3,"little",signed=True) for v in values)
    check = crc32(nonce + pack("<IB",sequence,lane) + body)
    data = body + pack("<I",check)
    return tuple(n for b in data for n in (b >> 4, b & 15))


def decode_anchor(nonce, seq, lane, nibbles):
    if len(nibbles) != PAYLOAD:
        raise Unknown("partial anchor")
    data = bytes((a << 4) | b for a,b in zip(nibbles[::2],nibbles[1::2]))
    if crc32(nonce + pack("<IB",seq,lane) + data[:12]) != int.from_bytes(data[12:],"little"):
        raise Unknown("anchor CRC")
    return tuple(int.from_bytes(data[i:i+3],"little",signed=True) for i in range(0,12,3))


def render_tx(rom, nonce, origin, upstream, source_lanes, signs, adc, allowed=True):
    """Actual stock packer consumes previous output while current raw RX is decoded."""
    cpu, completed, received = dma_fixture(rom,None)
    cpu.mem_write(WRITER,assemble_thumb("ssi_tx_measure.S"))
    cpu.mem_write(GAIN+2,pack("<hh",6001,8191))
    anchors = {}
    patterns = {start: [pattern(nonce,BASE_SEQUENCE+j,ch) for ch in range(2)]
                for j,start in enumerate(STARTS)}
    output = []
    for b in range(FRAMES//4):
        t = 4*b
        window = None
        if allowed:
            window = next((start for start in STARTS
                           if start-GUARD <= t < start+LENGTH+GUARD+PAYLOAD+END_GUARD),None)
        if window is not None and t == window:
            # received[-1] is the result of the PREVIOUS execution of the real
            # 7C12 -> 8100/D54E. Its corresponding gained OUTPUT is packed now.
            last = received[-1]
            seq = BASE_SEQUENCE + STARTS.index(window)
            anchors[window] = [encode(nonce,seq,ch,[last[i*4+ch] >> 8 for i in range(4)]) for ch in (0,1)]
        codes = []
        for i in range(t,t+4):
            for ch in range(4):
                nibble = 0
                if window is not None and ch < 2:
                    off = i-window
                    if 0 <= off < LENGTH:
                        nibble = patterns[window][ch][off]
                    elif LENGTH+GUARD <= off < LENGTH+GUARD+PAYLOAD:
                        nibble = anchors[window][ch][off-LENGTH-GUARD]
                codes.append(nibble)
        prior = unpack("<16I",read(cpu,OUTPUT,64))
        cpu.mem_write(NIBBLES,bytes(codes))
        cpu.reg_write(UC_ARM_REG_R0,OUTPUT)
        cpu.reg_write(UC_ARM_REG_R1,NIBBLES if window is not None else 0)
        call(cpu,WRITER)
        actual = unpack("<16I",read(cpu,OUTPUT,64))
        assert actual == (tuple((v & ~0xf0) | (n << 4) for v,n in zip(prior,codes)) if window is not None else prior)
        channel, rx2,rx0,tx0,tx2 = DMA_BANKS[b%2]
        completed.clear()
        completed.add(channel)
        src = [adc(origin+i-upstream) for i in range(t,t+4)]
        cpu.mem_write(STATE+rx2,ssi_words(signs[ch]*f[source_lanes[ch]] for f in src for ch in (0,1)))
        cpu.mem_write(STATE+rx0,ssi_words(v for f in src for v in f[:2]))
        call(cpu,ISR)
        a,b_pair = decode(read(cpu,STATE+tx0,32)), decode(read(cpu,STATE+tx2,32))
        for j in range(0,8,2):
            row = a[j:j+2]+b_pair[j:j+2]
            assert tuple(v >> 4 for v in row) == tuple(v >> 8 for v in prior[j*2:j*2+4])
            output.append(row)
    return output


def board(tx, origin, downstream, wiring, *, truncate=False):
    mask = 0xffffff00 if truncate else 0xffffffff
    return [tuple((tx[j][src] << 4) & mask if 0 <= j < len(tx) else 0
                  for src in wiring) for t in range(FRAMES) for j in (t-origin-downstream,)]


def port_words(adc, returned):
    ports = [bytearray(),bytearray()]
    for t,row in enumerate(returned):
        local = adc(t)
        for port in range(2):
            ch = 2*port
            ports[port] += pack("<4I", row[ch], (local[ch]<<8)&0xffffffff,
                                row[ch+1], (local[ch+1]<<8)&0xffffffff)
    return ports


def observe(sim, asm, adc, returned):
    """Run the 92-byte Blackfin diagnostic RX observer at every four-frame boundary."""
    ports = port_words(adc, returned)
    program = bytearray(constant(14,0x30000))
    for b in range(FRAMES//4):
        program += store_word(OBJECT, PORT0+64*b) + store_word(OBJECT+4,PORT1+64*b)
        program += constant(1,DESCRIPTOR)+dsp_call(SAMPLE,OBJECT)
    program += readout(((DESCRIPTOR,12),(STORED,FRAMES*32))) + halfwords(0x6000,HALT)
    elf = make_elf([(".main",ENTRY,program),(".desc",DESCRIPTOR,pack("<3I",STORED,FRAMES,0)),
                    (".rx0",PORT0,ports[0]),(".rx1",PORT1,ports[1]),(".sample",SAMPLE,asm(RX_SAMPLER.read_text()))])
    result = run_elf(sim,OPTIONS,elf,12+32*FRAMES)
    assert unpack("<3I",result[:12]) == (STORED,FRAMES,FRAMES)
    rows = [unpack("<8I",result[12+i*32:12+(i+1)*32]) for i in range(FRAMES)]
    return [tuple(signed24(x>>8) for x in row[:4]) for row in rows], [row[4:] for row in rows]


def complete_audio(sim, asm, adc, returned):
    ports = port_words(adc, returned)
    blocks = FRAMES // 4
    dma = b"".join(p[64*b:64*(b+1)] for b in range(blocks) for p in ports)
    factory, extension = runtime.source(DUMP.read_bytes())
    # Reuse the existing factory full-callback ELF for the longer trace. This
    # changes only the waveform fixture's block count, scoped to its construction.
    with patch.object(runtime, "BLOCKS", blocks):
        elf = runtime.fixture(factory, extension, None, asm, dma, 0, blocks, 3, True, configured=False)
    return run_elf(sim, OPTIONS, elf, blocks*192)


@dataclass(frozen=True)
class PathMeasurement:
    rx_slot: int
    local_adc_slot: int
    sign: int
    frame_delay: int


def measure(history, returns, nonce, *, block_ids, sequences=(BASE_SEQUENCE,BASE_SEQUENCE+1), authorized=True):
    # A counter belongs to the receiving DSP, and may start at any value. A
    # reported gap invalidates the measured sample distance. It is not a MCU clock.
    if not authorized or len(history) != len(returns) or len(block_ids)*4 != len(returns):
        raise Unknown("window unavailable or partial")
    if any(b != a+1 for a,b in zip(block_ids,block_ids[1:])):
        raise Unknown("gap in receiver history")
    measured = []
    arrivals = []
    for seq in sequences:
        marker = Window(nonce,seq).inspect(returns)
        if marker is None:
            raise Unknown("missing or ambiguous marker")
        current = []
        for lane,(slot,at) in enumerate(zip(marker.slots,marker.arrival_frames)):
            end = at+LENGTH+GUARD+PAYLOAD
            if end+END_GUARD > len(returns):
                raise Unknown("incomplete anchor tail")
            read_lane = [(r[slot] >> 4)&15 for r in returns]
            if any(read_lane[end:end+END_GUARD]):
                raise Unknown("anchor end guard")
            words = decode_anchor(nonce,seq,lane,read_lane[end-PAYLOAD:end])
            src,sign,idx = correlate(history,words)
            if at < idx:
                raise Unknown("negative delay")
            current.append(PathMeasurement(slot,src,sign,at-idx))
        if current[0].local_adc_slot == current[1].local_adc_slot or current[0].frame_delay != current[1].frame_delay:
            raise Unknown("inconsistent stereo path")
        measured.append(tuple(current))
        arrivals.append(marker.arrival_frames)
    if measured[0] != measured[1] or any(b <= a for a,b in zip(arrivals[0],arrivals[1])):
        raise Unknown("route or delay differs across anchors")
    return measured[0],tuple(arrivals)


def check(sim,asm,nonce):
    data = STOCK.read_bytes()
    assert sha256(data).hexdigest()==VSB_SHA and sha256(DUMP.read_bytes()).hexdigest()==DUMP_SHA
    ids = tuple(range(7817,7817+FRAMES//4))
    slots, polarity, wiring = (3,2),(-1,1),(2,3,1,0)
    def scenario(origin,down,up,adc=adc_samples):
        captured = render_tx(data[256:],nonce,origin,up,slots,polarity,adc)
        raw = board(captured,origin,down,wiring)
        history, returns = observe(sim,asm,adc,raw)
        return history,returns,captured
    successes=[]
    for origin,down,up in [(0,13,0),(4,9,0),(-11,17,5)]:
        hist,ret,_=scenario(origin,down,up)
        found, arrivals=measure(hist,ret,nonce,block_ids=ids)
        delay=down+4+up
        assert found==tuple(PathMeasurement(wiring.index(c),slots[c],polarity[c],delay) for c in (0,1))
        successes.append((found,arrivals))
        print(f"Receiver-only result {delay} frames. Input lanes {slots}, return slots {(3,2)}, signs {polarity}, arrivals {arrivals}.")
    assert successes[0][1]==successes[1][1] and successes[0][0]!=successes[1][0]
    def rejected(label,history,returned,which_nonce=nonce, **kwargs):
        try:measure(history,returned,which_nonce,block_ids=kwargs.pop("block_ids",ids),**kwargs)
        except Unknown as err:
            print(f"Rejected {label}: {err}")
        else:raise AssertionError(label)
    hist,ret,captured=scenario(0,13,0)
    plain = render_tx(data[256:],nonce,0,0,slots,polarity,adc_samples,allowed=False)
    dry_audio = complete_audio(sim,asm,adc_samples,board(plain,0,13,wiring))
    marked_audio = complete_audio(sim,asm,adc_samples,ret)
    assert dry_audio == marked_audio and len(set(dry_audio)) > 128
    print(f"Full factory DSP callback with native Tremolo over {FRAMES} frames: all {len(dry_audio)} monitored bytes match unmarked audio.")
    rejected("unauthorized",hist,ret,authorized=False)
    rejected("old nonce",hist,ret,bytes([nonce[0]^1])+nonce[1:])
    rejected("old sequence",hist,ret,sequences=(BASE_SEQUENCE-1,BASE_SEQUENCE))
    rejected("missing DSP callback",hist,ret,block_ids=tuple(x+(1 if i>=26 else 0) for i,x in enumerate(ids)))
    rejected("24-bit transport",hist,board(captured,0,13,wiring,truncate=True))
    corrupted=ret[:]
    t=STARTS[0]+13+LENGTH+GUARD+4
    corrupted[t]=tuple(v^0x10 if k==3 else v for k,v in enumerate(corrupted[t]))
    rejected("damaged anchor",hist,corrupted)
    # A hidden four-frame lane drop between sessions changes the delay estimate.
    broken=ret[:160]+ret[164:]+[(0,0,0,0)]*4
    rejected("four return frames dropped between anchors",hist,broken)
    duplicated=hist[:]
    duplicated[8:12]=hist[STARTS[0]-4:STARTS[0]]
    rejected("second copy within ADC history",duplicated,ret)
    for name,src in (("silence", lambda t: (0,0,0,0)),("periodic", lambda t: adc_samples(t%24))):
        h,r,_=scenario(0,13,0,src)
        rejected(name,h,r)
    print("The receiver dated the marked return against its own ADC history. No shared timestamp or Master activation.")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sim",required=True)
    p.add_argument("--assembler",required=True)
    p.add_argument("--objcopy",required=True)
    p.add_argument("--nonce",help="16 hex digits to reproduce a run")
    args=p.parse_args()
    nonce=bytes.fromhex(args.nonce) if args.nonce else token_bytes(8)
    if len(nonce)!=8:p.error("nonce must be 8 bytes")
    print("Measurement nonce:",nonce.hex())
    with TemporaryDirectory(prefix="kdj-adc-anchor-") as temp:
        def asm(source):
            return assemble_dsp(source,args.assembler,args.objcopy,Path(temp))
        check(args.sim,asm,nonce)
