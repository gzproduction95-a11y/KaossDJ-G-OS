"""Run two resident KAOSS DJ presets inside the four-frame Standalone callback."""

import argparse
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory

import fx_lab as fx
from check_dual_factory import (
    COPY, METER, RUN_CHAIN, WINDOWS, copy_asm, load, make_input, prepare_graph, preset,
)
from check_dsp_trace_rx import DESCS, SLOTS

dsp = fx.dsp
DATA = 0xFF800000
WORK = 0xFF900000
HISTORY = 0x20431C
SLOT_SIZE = 0xBB800
# The fifth stock history slot contains the first graph, temporary loader
# snapshot, release commands, and a second stereo FX Release delay.
A_DATA = 0x500000
A_WORK = A_DATA + 0x27E8 - 0x80
A_WINDOWS = ((DATA + 0x3C0, 0x27E8 - 0x3C0), (WORK + 0x80, 0x13B0 - 0x80))
LOADER_SNAPSHOT = 0x510000
RELEASE_COMMAND = 0x520000
A_TAIL = 0x530000
TAIL_BYTES = 384000
SAVE_A = 0x57000
RELOCATE = 0x5A000
HOOK = 0x5B000
POINTERS = 0x5C000
INPUT = 0x1000000
TRACE = 0x4100000
BLOCK = 4


def pointer_offsets(number):
    """Only visit known pointer fields. Some filter coefficients look like addresses."""
    # Each DMA descriptor contains a link, a sample address and a control word.
    data = [base + 12 * i + offset
            for base, count in ((0x3C0, 72), (0x20B0, 154))
            for i in range(count) for offset in (0, 4)]
    # Buses, transfer lists, callback arguments and release paths.
    data += list(range(0x7C0, 0x81C, 4)) + list(range(0x840, 0x864, 8))
    data += [0x864, 0x868, 0x870, *range(0x874, 0x888, 4), 0x88C, 0x894, 0x898,
             0x8A0, 0x8A8, 0x8B0, 0x8B8, 0x8BC, 0x8C4, 0x8D8, 0x8E0, 0x900]
    data += list(range(0xB0C, 0xB24, 4)) + list(range(0x1D9C, 0x1DB4, 4))
    data += [0x1FFC + 0x30 * i + 4 * j for i in range(4) for j in range(8)]
    work = [*range(0x9C, 0xB4, 4), 0xBC, 0xC0]
    work += [0xD90 + 40 * i + offset
             for i in range(5) for offset in (0, 4, 8, 16, 24, 28, 32, 36)]
    work += [0xE98, 0xE9C, 0xEA0, 0xED4, 0xED8, 0xEFC, 0xF00, 0xF44, 0xF48]
    if number == 52:
        data += [0xB3C, 0xB40, 0x11C8, 0x11F0, 0x1214, 0x1218,
                 0x147C, 0x1498, 0x149C, 0x14A0, 0x14A4]
        work += [0x3D4, 0x3DC, 0x3E4, 0x3EC]
    elif number == 75:
        work += list(range(0x398, 0x3B0, 4))
    else:
        raise ValueError(number)
    return data + [A_WORK - A_DATA + offset for offset in work]


def relocate_asm(count):
    return f"""
.text
{load('P3', A_DATA)}
{load('P2', POINTERS)}
{load('R0', DATA)}
{load('R1', WORK)}
{load('R2', A_DATA)}
{load('R3', A_WORK)}
{load('P1', count)}
{load('R4', 0x27E8)}
{load('R7', 0x13B0)}
LSETUP(nextword,finish) LC0=P1;
nextword:
    R5=W[P2++] (Z);
    P0=R5;
    P0=P0+P3;
    R5=[P0];
    R6=R5-R0;
    CC=R6<R4 (IU);
    IF !CC JUMP second;
    R5=R6+R2;
    JUMP finish;
second:
    R6=R5-R1;
    CC=R6<R7 (IU);
    IF !CC JUMP finish;
    R5=R6+R3;
finish:
    [P0]=R5;
RTS;
"""


def release_command(stage, index, at, blocks):
    """Capture stock release targets during setup. Commit only audio-side words on lift."""
    if at is None:
        return b"", ""
    number, xy, _ = stage
    targets = {
        52: ((0x734, 0x1F10), (0x98,)),
        75: ((0x7B8, 0xADC, 0x1D6C, 0x1D78, 0x1F10),
             (0x98, 0x404, 0x410, 0x490, 0x494, 0x4A0)),
    }
    table = RELEASE_COMMAND + index * 0x100
    setup = (dsp.constant(0, 516 * xy[0]) + dsp.constant(1, 516 * xy[1])
             + dsp.constant(2, 0) + dsp.call(0xADE58E))
    apply = [load("R0", blocks - at // BLOCK), "CC=R7==R0;",
             f"IF !CC JUMP held{index};", load("P1", table)]
    live_bases = (A_DATA, A_WORK) if index == 0 else (DATA, WORK)
    for original, live, offsets in zip((DATA, WORK), live_bases, targets[number]):
        apply.append(load("P2", live))
        for offset in offsets:
            # R0=[P1], then [P1]=R0 at the next command word.
            setup += dsp.constant(9, original + offset) + dsp.halfwords(0x9108)
            setup += dsp.constant(9, table) + dsp.halfwords(0x9308)
            table += 4
            apply.append(f"R0=[P1++]; [P2+{offset}]=R0;")
    apply.append(f"held{index}: NOP;")
    return setup, "\n".join(apply)


def prepare_stages(engine, stages, releases, blocks):
    """Use the factory loader twice before audio starts. Only B stays at the stock address."""
    assert HISTORY + 4 * SLOT_SIZE <= A_DATA < LOADER_SNAPSHOT
    assert A_WORK + 0x13B0 <= LOADER_SNAPSHOT
    assert LOADER_SNAPSHOT + sum(size for _, size in WINDOWS) <= RELEASE_COMMAND < A_TAIL
    assert A_TAIL + TAIL_BYTES <= HISTORY + 5 * SLOT_SIZE
    for number, _, _ in stages:
        recipe = engine.preset(number)
        modules = tuple(recipe[fx.FIRST + i * fx.STRIDE] for i in range(5))
        assert modules == {52: (9, 35, 1, 1, 1), 75: (37, 1, 1, 1, 1)}[number]

    release_a, apply_a = release_command(stages[0], 0, releases[0], blocks)
    release_b, apply_b = release_command(stages[1], 1, releases[1], blocks)
    save = dsp.constant(1, 0) + dsp.call(COPY, LOADER_SNAPSHOT)
    restore = dsp.constant(1, 1) + dsp.call(COPY, LOADER_SNAPSHOT)
    code = save + preset(engine, *stages[0])
    code += dsp.constant(1, 0) + dsp.call(SAVE_A, A_DATA + 0x3C0)
    code += release_a + restore
    # Both presets need at most two consecutive external slots. The loader
    # reads the new base from each 40-byte context before binding the module.
    for index, slot in enumerate((2, 3, 0, 1)):
        code += fx.absolute_write(WORK + 0xD90 + index * 40 + 12, HISTORY + slot * SLOT_SIZE)
    code += preset(engine, *stages[1])
    if release_b:
        code += save + release_b + restore
    code += dsp.call(RELOCATE)
    # Clear A's own tail. Update just the known L/R pointers, including the cursors.
    code += dsp.constant(1, 0) + dsp.constant(2, TAIL_BYTES) + dsp.call(0xEA0BE8, A_TAIL)
    for pair in (A_DATA + 0xB04, A_DATA + 0x1D94, A_WORK + 0xE88):
        code += fx.absolute_write(pair, A_TAIL)
        code += fx.absolute_write(pair + 4, A_TAIL + TAIL_BYTES // 2)

    # Keep A's two release writes and four reads. Only the original B graph
    # serves the deck processors. Its final eight entries all feed the dummy sink.
    for start, end_flags in ((0x3C0, 0x10005), (0x570, 0x10007)):
        code += fx.absolute_write(A_DATA + start + 12, A_DATA + start + 8 * 12)
        code += fx.absolute_write(A_DATA + start + 11 * 12 + 8, end_flags)
        code += fx.absolute_write(DATA + start + 27 * 12 + 8, end_flags)
    return code, apply_a + "\n" + apply_b


def callback_hook():
    # The trace pointer records both the actual mix entering A and A's output.
    return f"""
.text
LINK 12;
{load('P0', DATA + 0x908)}
{load('P1', A_DATA + 0x908)}
R0=[P0]; R1=[P0+4];
[P1]=R0; [P1+4]=R1;
{load('P0', METER + 4)}
P2=[P0];
[P2++]=R0; [P2++]=R1;
[P0]=P2;
{load('R0', A_DATA + 0x720)}
{load('R1', A_WORK + 0xE8)}
{load('P1', 0xFFA03276)}
CALL (P1);
{load('P0', DATA + 0x908)}
{load('P1', A_DATA + 0x908)}
R0=[P1+16]; R1=[P1+20];
[P0]=R0; [P0+4]=R1;
{load('P0', METER + 4)}
P2=[P0];
[P2++]=R0; [P2++]=R1;
[P0]=P2;
{load('R0', DATA + 0x720)}
{load('R1', WORK + 0xE8)}
{load('P1', 0xFFA03276)}
CALL (P1);
UNLINK;
RTS;
"""


def runner_asm(size, events):
    # Feed both serial receive ports. Time from the event check through return
    # from the stock callback. Read the Master buffer and SPORT0 outside the timer.
    return f"""
.text
LINK 0;
[--SP]=(R7:4,P5:3);
SP += -16;
R0=SYSCFG; BITSET(R0,1); SYSCFG=R0;
{load('P3', INPUT)}
{load('P4', TRACE + size * 2)}
{load('P5', TRACE + size * 3)}
{load('R7', size // 32)}
block:
    {load('P0', DATA)}
    {load('P1', DATA + 0x180)}
    .rept 4
    R0=[P3++]; R1=[P3++];
    [P0++]=R0; [P0++]=R0; [P0++]=R1; [P0++]=R1;
    R0=R0>>>1; R1=R1>>>1;
    [P1++]=R1; [P1++]=R1; [P1++]=R0; [P1++]=R0;
    .endr
    R0=CYCLES;
    [SP+12]=R0;
    {events}
    {load('R0', dsp.OBJECT)}
    {load('P1', 0xE9EB4E)}
    CALL(P1);
    R0=CYCLES;
    R1=[SP+12];
    R0=R0-R1;
    {load('P0', METER)}
    R1=[P0]; R0=MAX(R1,R0); [P0]=R0;
    {load('P0', WORK + 0x40)}
    .rept 8
    R0=[P0++]; [P4++]=R0;
    .endr
    {load('P1', dsp.OBJECT)}
    P1=[P1+8];
    .rept 8
    R0=[P0++]; [P5++]=R0;
    P1+=4; R1=[P1++];
    CC=R0==R1;
    IF !CC JUMP mismatch;
    .endr
    R7+=-1;
    CC=R7==0;
    IF !CC JUMP block;
{load('P1', TRACE)}
{load('P0', size * 4)}
LSETUP(dump,emit) LC0=P0;
dump: R0=B[P1++] (Z);
emit: .short 0xf880;
SP+=16;
(R7:4,P5:3)=[SP++];
UNLINK;
RTS;
mismatch:
    EXCPT 1;
"""


def standalone(engine, stages, releases, samples, opts):
    sections = {addr: bytearray(data) for addr, data in engine.fixture.sections.items()}
    sections[4] = bytearray(engine.region(4, 0x3100 - 4))
    del sections[0x2000]
    # Borrow just the mixer data and setup, retaining the real FX processor.
    _, setup, mixed = dsp.initialize(sections, dsp.SILENCE, dsp.SILENCE, 3, 127, False, None)
    for addr in (DATA, WORK):
        sections[addr] = mixed[addr]
    put = prepare_graph(sections, opts.rate)
    put(dsp.OBJECT + 16, struct.pack("<3I", DATA + 0x720, WORK + 0xE8, DATA + 0x908))
    assert engine.region(0xE9E618, 8) == dsp.constant(9, 0xFFA03276)
    put(0xE9E618, dsp.constant(9, HOOK))  # Route 3, after the two decks are mixed.

    # Preserve the context's assigned history address and clear just its two slots.
    assert engine.region(0xADEA46, 4) == bytes.fromhex("ff e3 41 b3")
    assert engine.region(0xADE9C0, 12) == bytes.fromhex("38 30 00 60 ff e3 82 b3 30 30 07 30")
    assert engine.region(0xADE9D8, 8) == bytes.fromhex("22 e1 00 98 42 e1 3a 00")
    put(0xADEA46, dsp.halfwords(0x3002, 0))  # R0=R2 after [P5+12] was read
    put(0xADE9C0, dsp.constant(9, WORK + 0xD90 + 12) + dsp.halfwords(0x910E, 0))
    put(0xADE9D8, dsp.constant(2, 2 * SLOT_SIZE))

    code = dsp.constant(14, dsp.STACK - 128) + dsp.call(0xEA0858) + dsp.call(0x26BC, DATA)
    for address in (0xAD517C, 0xADEBDA, 0xE9D880, 0xFFA0BB62, 0xFFA0BBD6, 0xFFA0BED4, 0xFFA0BD68):
        code += dsp.call(address)
    code += setup
    for slot, desc in zip(SLOTS, DESCS):
        code += fx.absolute_write(slot, desc + 32)
    code += dsp.call(0xFFA09DB0, 12000)
    init, events = prepare_stages(engine, stages, releases, len(samples) // 32)
    code += init + dsp.call(RUN_CHAIN) + dsp.readout(((METER, 8),)) + dsp.halfwords(0x6000, dsp.HALT)
    assert dsp.ENTRY + len(code) < dsp.STACK - 1024
    offsets = pointer_offsets(stages[0][0])
    with TemporaryDirectory(prefix="kdj-dual-") as name:
        temp = Path(name)

        def assemble(source, stem):
            path = temp / f"{stem}.S"
            path.write_text(source)
            return fx.assemble(path, opts.assembler, opts.objcopy, temp)

        kernel = fx.assemble(fx.LAB / "dual_active_slots.S", opts.assembler, opts.objcopy, temp)
        for lo, hi in ((0x3334, 0x33E8), (0x3444, 0x3456), (0x3536, 0x3616)):
            patch = kernel[lo - 0x3334:hi - 0x3334]
            assert len(patch) == hi - lo
            put(0xFFA00000 + lo, patch)
        program = [
            (".entry", dsp.ENTRY, code),
            (".copy", COPY, assemble(copy_asm(), "loader_copy")),
            (".save", SAVE_A, assemble(copy_asm(A_WINDOWS), "save_a")),
            (".fields", POINTERS, struct.pack(f"<{len(offsets)}H", *offsets)),
            (".rebase", RELOCATE, assemble(relocate_asm(len(offsets)), "relocate")),
            (".run", RUN_CHAIN, assemble(runner_asm(len(samples), events), "run")),
            (".meter", METER, struct.pack("<2I", 0, TRACE)),
            (".hook", HOOK, assemble(callback_hook(), "hook")),
            (".mdma", 0x51000, engine.dma),
            (".input", INPUT, samples),
        ]
        elf_path = temp / "dual.elf"
        elf_path.write_bytes(dsp.make_elf(program + [(f".image{a:x}", a, b) for a, b in sections.items()]))
        limit = 100_000_000 + opts.frames * 16_000
        cmd = [engine.sim, *dsp.SIM_OPTIONS[:-1], "--memory-region=0xffc00000,0x10000",
               f"--watch-cycles-break={limit}", str(elf_path)]
        out = subprocess.run(cmd, capture_output=True, timeout=420)
    size = len(samples)
    if out.returncode or len(out.stdout) != 4 * size + 8:
        raise RuntimeError(f"Simulator exit {out.returncode}, {len(out.stdout)} bytes, {out.stderr[-500:]!r}")
    cycles, end = struct.unpack("<II", out.stdout[-8:])
    assert end == TRACE + 2 * size, "Expected exactly one chain per stereo frame"
    received = b"".join(out.stdout[i:i + 8] for i in range(0, size * 2, 16))
    first = b"".join(out.stdout[i + 8:i + 16] for i in range(0, size * 2, 16))
    second = out.stdout[2 * size:3 * size]
    master = out.stdout[3 * size:-8]
    assert all(map(any, (received, first, second, master))), "Unexpected silent path"
    return received, first, second, cycles


def check(engine, stages, releases, opts):
    samples = make_input(opts.frames)
    source, first, second, cycles = standalone(engine, stages, releases, samples, opts)
    for stage, at, actual in zip(stages, releases, (first, second)):
        number, xy, depth = stage
        result = engine.run(engine.preset(number), source, xy=xy, depth=depth, rate=opts.rate,
                            standalone_init=True, release_at=at)
        if result.pcm != actual:
            offset = next(i for i, (x, y) in enumerate(zip(result.pcm, actual)) if x != y)
            raise AssertionError(f"Program {number} first mismatch at stereo frame {offset // 8}")
        source = result.pcm
    budget = 516_096_000 * BLOCK // opts.rate
    print(f"{stages[0][0]} → {stages[1][0]}, {opts.rate} Hz, XY {opts.xy}, depth {opts.depth}, lift {releases}: "
          f"{opts.frames} frames match both references, SPORT0 matches Master, "
          f"peak {cycles}/{budget} simulated cycles ({100 * cycles / budget:.2f}%)", flush=True)
    assert 0 < cycles < budget, "Four-frame budget exceeded"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sim", required=True, type=Path)
    parser.add_argument("--assembler", required=True, type=Path)
    parser.add_argument("--objcopy", required=True, type=Path)
    parser.add_argument("--frames", type=int, default=32768)
    parser.add_argument("--rate", type=int, choices=(44100, 48000), default=48000)
    parser.add_argument("--pair", nargs=2, type=int, choices=(52, 75), default=(52, 75))
    parser.add_argument("--xy", nargs=4, type=int, metavar=("X1", "Y1", "X2", "Y2"),
                        default=(106, 116, 95, 32))
    parser.add_argument("--depth", nargs=2, type=int, default=(127, 127))
    parser.add_argument("--lift", choices=("held", "staggered", "together"), default="staggered")
    opts = parser.parse_args()
    if not __debug__:
        parser.error("Run with assertions enabled.")
    if not 128 <= opts.frames <= 288000 or opts.frames % 16:
        parser.error("Use a multiple of 16 between 128 and 288000 frames.")
    if not all(0 <= value <= 127 for value in (*opts.depth, *opts.xy)):
        parser.error("Depth and XY must be in the range 0–127.")
    releases = {"held": (None, None), "staggered": (opts.frames // 4, opts.frames // 2),
                "together": (opts.frames // 2, opts.frames // 2)}
    stages = ((opts.pair[0], opts.xy[:2], opts.depth[0]), (opts.pair[1], opts.xy[2:], opts.depth[1]))
    fx.SUPPORTED_STOCK += (37,)
    engine = fx.Engine(opts.sim, opts.assembler, opts.objcopy)
    check(engine, stages, releases[opts.lift], opts)


if __name__ == "__main__":
    main()
