"""Exercise the experimental Blackfin sender and the 1.06 semaphore, FIFO and DMA instructions."""

import argparse
from hashlib import sha256
from pathlib import Path
from struct import pack, pack_into, unpack_from
from tempfile import TemporaryDirectory

from check_dsp_mix import (DUMP, DUMP_SHA, ENTRY, HALT, call, constant, halfwords,
                           make_elf, readout, run_elf)
from check_dsp_trace_rx import assemble
from dsp_trace_capture import DESCRIPTOR, decode_capture
from dsp_trace_seal_fixture import check_refusals, native_seal, simulated_drain
from dsp_trace_transfer import Fragment, parse_message, recover, sysex_messages
from extract_dsp_region import extract_region


HERE = Path(__file__).resolve().parent
SECTIONS = ((0xFFA08078, 0x9A), (0xFFA082C0, 0x78), (0xB04AA6, 0x2C),
            (0xB04CCE, 0xD4), (0xB04A36, 0x38), (0xB04B7C, 0x7E), (0xB049CA, 0x36))
OPTIONS = ("--environment=virtual", "--model=bf527", "--memory-region=0xffa00000,0x10000",
           "--memory-region=0xff800000,0x10000", "--memory-region=0xffc00000,0x4000",
           "--watch-cycles-break=100000")
PROTOTYPE, BUFFER, STATE, RESULT = 0x700000, 0x100000, 0x27000, 0x29000
FIFO, FIFO_STATE, CAPACITY = 0xACB860, 0xE93834, 0x8000
SID = 129
PANEL = bytes.fromhex("b6 70 7f")


def simulated_capture(sim, sampler):
    """One four-frame synthetic callback, copied and committed by the real sampler instructions."""
    desc, capture, obj = 0x25000, 0x26000, 0x28000
    s0, s1 = 0x31000, 0x32000
    rings = [bytes((seed + i * 93) % 256 for i in range(64)) for seed in (37, 154)]
    program = (constant(14, 0x30000) + constant(1, desc) + call(PROTOTYPE, obj)
               + readout(((desc, 12), (capture, 128))) + halfwords(0x6000, HALT))
    elf = make_elf([(".test", ENTRY, program), (".sampler", PROTOTYPE, sampler),
                    (".desc", desc, DESCRIPTOR.pack(capture, 4, 0)),
                    (".obj", obj, pack("<II", s0, s1)),
                    (".s0", s0, rings[0]), (".s1", s1, rings[1])])
    frame = run_elf(sim, OPTIONS, elf, 140)
    assert DESCRIPTOR.unpack_from(frame) == (capture, 4, 4)
    expected = bytearray()
    for base in range(0, 64, 16):
        for first in (4, 0):
            for ring in rings:
                for n in (first, first + 8):
                    expected += ring[base+n:base+n+4]
    assert frame[12:] == expected
    return frame


def stock_queue_fixture(busy=0, rd=0, wr=0, available=1):
    sem, table = 0x690000, 0x691000
    semaphore = bytearray(0x40)
    pack_into("<I", semaphore, 0x20, sem + 0x20)
    pack_into("<II", semaphore, 0x30, 1, available)
    return [
        (".queue", FIFO_STATE, pack("<IIII", busy, rd, wr, 0)),
        (".ring", FIFO, bytes([0xac]) * CAPACITY), (".sem", sem, semaphore),
        (".table", 0xFF803500, pack("<I", table)),
        (".slot", table + 0x17 * 8, pack("<I", sem)),
    ]


def one_call(sim, sections, blob, offset, *, sid=SID, frozen=1, data_ptr=BUFFER,
             length=None, busy=0, rd=0, wr=0, available=1, panel_before=False,
             panel_after=False, null_state=False):
    """Synthetic idle or contended starting state; real acquire, append, DMA setup and release."""
    count = len(blob) if length is None else length
    # Observe a small neighborhood of each candidate cursor and ring origin.
    ring_start = min(rd, wr)
    ranges = ((FIFO, 48), (FIFO + ring_start, min(48, CAPACITY - ring_start)))
    fields = ((RESULT, 4), (FIFO_STATE, 16), (0x690034, 4), (0xFFC00E44, 16), *ranges)
    program = bytearray(constant(14, 0x640000))
    panel_write = constant(1, len(PANEL)) + call(0xB04CCE, 0x29500)
    if panel_before:
        program += panel_write
    program += constant(1, offset) + call(PROTOTYPE, 0 if null_state else STATE)
    program += constant(9, RESULT) + halfwords(0x9308)   # [P1]=R0
    if panel_after:
        program += panel_write
    program += readout(fields) + halfwords(0x6000, HALT)
    memory = [
        (".harness", ENTRY, program),
        (".state", STATE, pack("<IIII", frozen, sid, data_ptr, count)),
        (".snapshot", BUFFER, blob or b"\0"),
        (".panel", 0x29500, PANEL),
    ]
    out = run_elf(sim, OPTIONS, make_elf(sections + memory + stock_queue_fixture(busy, rd, wr, available)),
                  sum(n for _, n in fields))
    status, live_busy, read, write, segment, sem, dma, flags, _, dma_count = unpack_from("<i9I", out)
    return (status, live_busy, read, write, segment, sem, dma, flags, dma_count,
            out[40:88], out[88:])


def verify(sim, sections, snapshot, wire):
    def sent(blob, offset, **kw):
        result = one_call(sim, sections, blob, offset, **kw)
        status, busy, rd, wr, segment, sem, dma, flags, dma_n, first, tail = result
        wanted = blob[offset:offset+14]
        assert status == len(wanted) and (busy, sem, flags) == (1, 1, 1)
        start = rd - 2
        before = kw.get("wr", 0)
        storage = first if start == 0 else tail
        assert start in (0, before) and storage[:2] == pack(">H", segment)
        packet = storage[2:2+segment]
        assert parse_message(packet) == Fragment(kw.get("sid", SID), offset, len(blob), wanted)
        assert (dma, dma_n) == (FIFO + rd, segment)
        used = 2 + segment
        if kw.get("panel_after"):
            assert storage[used:used+5] == pack(">H", 3) + PANEL
            used += 5
        assert wr == (start + used) % CAPACITY
        return packet

    offsets = list(range(0, len(snapshot), 14))
    frames = list(sysex_messages(wire))
    assert len(frames) == len(offsets)
    assert sent(snapshot, offsets[0]) == frames[0]
    assert sent(snapshot, offsets[-1]) == frames[-1]
    expected = decode_capture(snapshot[:12], snapshot[12:-4])
    assert recover(b"".join(reversed(frames)) + frames[0], SID) == (
        expected, sha256(snapshot[12:-4]).hexdigest())
    for tail in range(1, 15):
        sent(bytes((i * 149 + 17) % 256 for i in range(30)), 30 - tail)
    large = bytes((i * 151 + 197) % 256 for i in range(16481))
    sent(large, 16384 + 73, sid=16383)
    for free_tail in (1, 2, 3, 25, 38, 39, 40, 41, 42, 43, 47):
        pos = CAPACITY - free_tail
        assert sent(snapshot, 0, rd=pos, wr=pos) == frames[0]
    assert sent(snapshot, 0, panel_after=True) == frames[0]
    before = one_call(sim, sections, snapshot, 0, panel_before=True)
    assert before[:9] == (0, 1, 2, 5, 3, 1, FIFO+2, 1, 3)
    assert before[9][:7] == pack(">H", 3) + PANEL + bytes([0xac]) * 2
    for options, status in [
        ({"busy": 1}, 0), ({"available": 0}, 0), ({"rd": 4, "wr": 9}, 0),
        ({"rd": 32765, "wr": 3}, 0), ({"frozen": 0}, 0), ({"frozen": 2}, 0),
        ({"null_state": True}, -1), ({"sid": 1 << 14}, -1), ({"data_ptr": 0}, -1),
        ({"data_ptr": 0xFFFFFFF0}, -1), ({"length": 0}, -1), ({"length": 1 << 21}, -1),
        ({"offset": len(snapshot)}, -1), ({"offset": 0xffffffff}, -1),
    ]:
        offset = options.pop("offset", 0)
        r = one_call(sim, sections, snapshot, offset, **options)
        assert r[:9] == (status, options.get("busy", 0), options.get("rd", 0),
                          options.get("wr", 0), 0, options.get("available", 1), 0, 0, 0)
        assert all(value == 0xac for value in r[9] + r[10])
    print(f"{len(snapshot)} bytes, {len(frames)} native FIFO packets; stock semaphore and DMA setup passed.")
    print("Every chunk length, offset>16 KiB, repeat/reorder, ring tail, panel order, busy/invalid passed.")
    assert b"".join(frames) == wire


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assembler", required=True)
    parser.add_argument("--objcopy", required=True)
    parser.add_argument("--sim", required=True)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--capture-dir", type=Path, help="descriptor/payload exported by check_dsp_trace_rx")
    source.add_argument("--allocation", type=Path, help="single simulated allocation from check_dsp_trace_observer")
    parser.add_argument("--wire-output", type=Path, help="create a new file from native FIFO bytes, session 129")
    args = parser.parse_args()
    stock = DUMP.read_bytes()
    assert sha256(stock).hexdigest() == DUMP_SHA
    with TemporaryDirectory() as tmp:
        sender = assemble(HERE / "dsp_trace_tx.S", args.assembler, args.objcopy, Path(tmp))
        sampler = assemble(HERE / "dsp_trace_rx.S", args.assembler, args.objcopy, Path(tmp))
        finalizer = assemble(HERE / "dsp_trace_seal.S", args.assembler, args.objcopy, Path(tmp))
        drain = simulated_drain(args.assembler, args.objcopy, Path(tmp))
    sections = [(f".stock{a:x}", a, extract_region(stock, 2, a, n)) for a, n in SECTIONS]
    sections.append((".sender", PROTOTYPE, sender))
    if args.allocation:
        allocation = args.allocation.read_bytes()
        _, capacity, committed = DESCRIPTOR.unpack_from(allocation)
        if len(allocation) != 16 + capacity * 32:
            raise ValueError("allocation length disagrees with descriptor capacity")
        decode_capture(allocation[:12], allocation[12:12+32*committed])
    elif args.capture_dir:
        desc = (args.capture_dir / "simulated-descriptor.bin").read_bytes()
        payload = (args.capture_dir / "simulated-payload.bin").read_bytes()
        decode_capture(desc, payload)
        _, capacity, _ = DESCRIPTOR.unpack(desc)
        allocation = (desc + payload).ljust(16 + 32*capacity, b"\xac")
    else:
        allocation = simulated_capture(args.sim, sampler) + b"\x89\x92\x71\x56"
    snapshot, wire = native_seal(args.sim, OPTIONS, sections, finalizer, PROTOTYPE,
                                 stock_queue_fixture(), drain, SID, allocation)
    check_refusals(args.sim, OPTIONS, finalizer)
    verify(args.sim, sections, snapshot, wire)
    print(f"Native {len(finalizer)}-byte finalizer: in-place CRC32 {snapshot[-4:][::-1].hex()}, exact zlib match.")
    print(f"Sender {len(sender)} bytes. Capture SHA256 {sha256(snapshot).hexdigest()}; wire {len(wire)} bytes.")
    if args.wire_output:
        with args.wire_output.open("xb") as fp:
            fp.write(wire)


if __name__ == "__main__":
    main()
