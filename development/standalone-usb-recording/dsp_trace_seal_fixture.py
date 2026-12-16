"""Blackfin CPU fixtures for publishing a CRC-sealed, single-allocation trace object."""

from pathlib import Path
from struct import pack, unpack_from
from zlib import crc32

from check_dsp_mix import ENTRY, HALT, call, constant, halfwords, make_elf, readout, run_elf
from check_dsp_trace_rx import assemble
from dsp_trace_transfer import parse_message


SEAL, CONTEXT, DRIVER, DUMP_OBJECT = 0x720000, 0x730000, 0x740000, 0x760000
DRAIN = 0x790000
GUARD = b"\x93\x72\xc0\xfd" * 2
OUTC_R0 = halfwords(0xF880)
SLICE = 96


def simulated_drain(assembler, objcopy, directory):
    """An ELF test peer for the UART. OUTC each programmed DMA byte, then model TX completion."""
    source = Path(directory) / "drain_fixture.S"
    source.write_text("""
    .text
    P0.L = 0x0e44; P0.H = 0xffc0;
    P1 = [P0];                     /* actual DMA source, set by 1.06 */
    R1 = W[P0 + 12] (Z);           /* actual DMA count */
    CC = R1 == 0;
    IF CC JUMP .Lbad;
    R2 = 39;
    CC = R1 <= R2 (IU);
    IF !CC JUMP .Lbad;
    R3 = R1;
.Lwire:
    R0 = B[P1++] (Z);
    .short 0xf880                  /* simulator OUTC R0 */
    R3 += -1;
    CC = R3 == 0;
    IF !CC JUMP .Lwire;
    P0.L = 0x3834; P0.H = 0x00e9;
    R0 = [P0 + 4];
    R0 = R0 + R1;
    R2 = 0x7fff;
    R0 = R0 & R2;
    R2 = [P0 + 8];
    CC = R0 == R2;
    IF !CC JUMP .Lbad;
    [P0 + 4] = R0;                 /* empty queue after this DMA segment */
    R0 = 0; B[P0] = R0;
    RTS;
.Lbad:
    .short 0xf8c4                  /* HALT: test output length will fail */
""")
    return assemble(source, assembler, objcopy, directory)


def native_seal(sim, options, sections, finalizer, sender, queue, drain, sid, allocation, *,
                seal_address=SEAL, step=None):
    pcm, capacity, committed = unpack_from("<III", allocation)
    base = pcm - 12
    count = 12 + committed * 32
    assert base % 4 == 0 and len(allocation) == 16 + capacity * 32
    assert committed and not committed % 4 and 0 <= capacity - committed < 4
    body = allocation[:count]
    initial_crc_slot = allocation[count:count+4]
    size = len(body) + 4
    checks = (count + SLICE - 1) // SLICE
    init = pack("<7I", 0, sid, base, 0, len(allocation), 0, 0)
    sender_call = constant(1, 0) + call(sender, CONTEXT) + OUTC_R0
    program = bytearray(constant(14, 0x640000) + sender_call)
    for index in range(checks):
        work = constant(1,0)+call(step,CONTEXT) if step is not None and index < checks-1 else call(seal_address,CONTEXT)
        program += work + OUTC_R0
        program += readout(((CONTEXT, 4), (CONTEXT+20, 8), (base+count, 4)))
        if index == 0:
            program += sender_call  # should still be private after the first 96 bytes
    program += call(seal_address, CONTEXT) + OUTC_R0  # additional poll is idempotent
    counts = [min(14, size-off) for off in range(0, size, 14)]
    lengths = [23 + n + (n+6)//7 for n in counts]
    for i in range(len(counts)):
        program += constant(1, i*14) + call(step or sender, CONTEXT) + OUTC_R0 + call(DRAIN)
    program += call(DUMP_OBJECT) + halfwords(0x6000, HALT)
    dump = readout(((CONTEXT, 28), (base-8, 16 + len(allocation)))) + halfwords(0x0010)
    memory = [(".entry", ENTRY, call(DRIVER) + halfwords(0x6000, HALT)),
              (".sealtest", DRIVER, program), (".view", DUMP_OBJECT, dump),
              (".seal", seal_address, finalizer), (".peer", DRAIN, drain), (".context", CONTEXT, init),
              (".allocation", base-8, GUARD + allocation + GUARD)]
    layout = sorted((addr, addr + len(data), name) for name, addr, data in sections + queue + memory)
    for (_, end, name), (next_start, _, neighbor) in zip(layout, layout[1:]):
        if end > next_start:
            raise ValueError(f"offline fixture regions overlap: {name} and {neighbor}")
    options = tuple(o for o in options if not o.startswith("--watch-cycles-break"))
    options += ("--watch-cycles-break=18000000",)
    expected_size = 1 + checks*17 + 1 + 1 + len(counts) + sum(lengths) + 28 + 16 + len(allocation)
    observed = run_elf(sim, options, make_elf(sections + queue + memory), expected_size)
    assert observed[0] == 0
    cursor = 1
    for i in range(checks):
        ready, state, processed, rolling, trailer = unpack_from("<BIIII", observed, cursor)
        cursor += 17
        n = min((i+1)*SLICE, count)
        final = n == count
        assert (ready, state, processed) == (int(final), 1 if final else 2, n)
        assert rolling == (crc32(body[:n]) ^ 0xffffffff)
        assert pack("<I", trailer) == (pack("<I", crc32(body)) if final else initial_crc_slot)
        if i == 0:
            assert observed[cursor] == 0
            cursor += 1
    assert observed[cursor] == 1
    cursor += 1
    wire = bytearray()
    rebuilt = bytearray()
    for i, (n, length) in enumerate(zip(counts, lengths)):
        assert observed[cursor] == n
        packet = observed[cursor+1:cursor+1+length]
        fragment = parse_message(packet)
        assert (fragment.session, fragment.offset, fragment.total) == (sid, i*14, size)
        assert len(fragment.data) == n
        rebuilt += fragment.data
        wire += packet
        cursor += length+1
    assert unpack_from("<7I", observed, cursor) == (
        1, sid, base, size, len(allocation), count, crc32(body) ^ 0xffffffff)
    cursor += 28
    region = observed[cursor:]
    assert region[:8] == region[-8:] == GUARD
    sealed = region[8:-8]
    assert sealed[:count] == body and unpack_from("<I", sealed, count) == (crc32(body),)
    assert sealed[size:] == allocation[size:]
    assert rebuilt == sealed[:size]
    return sealed[:size], bytes(wire)


def check_refusals(sim, options, finalizer):
    """A single poll while incomplete, with short or inconsistent storage, or invalid progress."""
    base = 0x98000
    capacity = 4
    length = 16 + 32*capacity
    context = (0, 129, base, 0, length, 0, 0)
    descriptor = (base+12, capacity, 4)
    tests = [
        (context, (base+12, 4, 0), 0),
        (context, (base+12, 4, 1), 255),
        (context, (base+12, 4, 8), 255),
        (context, (base+16, 4, 4), 255),
        (context, (base+12, 3, 0), 255),
        (context, (base+12, 65536, 4), 255),
        ((0, 129, base, 0, length-1, 0, 0), descriptor, 255),
        ((0, 129, base, 0, 15, 0, 0), descriptor, 255),
        ((0, 16384, base, 0, length, 0, 0), descriptor, 255),
        ((0, 129, 0xfffffff0, 0, length, 0, 0), descriptor, 255),
        ((0, 129, base+1, 0, length, 0, 0), descriptor, 255),
        ((0, 129, 0, 0, length, 0, 0), descriptor, 255),
        ((3, 129, base, 0, length, 0, 0), descriptor, 255),
        ((2, 129, base, 0, length, length-4, 1234), descriptor, 255),
    ]
    for state, fields, expected in tests:
        allocation = GUARD + pack("<3I", *fields) + bytes([0xac])*(length-12) + GUARD
        state = pack("<7I", *state)
        program = (constant(14, 0x640000) + call(SEAL, CONTEXT) + OUTC_R0
                   + readout(((CONTEXT, len(state)), (base-8, len(allocation))))
                   + halfwords(0x6000, HALT))
        elf = make_elf([(".test", ENTRY, program), (".seal", SEAL, finalizer),
                        (".ctx", CONTEXT, state), (".alloc", base-8, allocation)])
        assert run_elf(sim, options, elf, 1+len(state)+len(allocation)) == bytes([expected])+state+allocation
