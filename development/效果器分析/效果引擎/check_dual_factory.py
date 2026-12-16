"""Check two intact factory programs with state banks in one Blackfin simulator."""

import argparse
import math
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory

import fx_lab as fx

dsp = fx.dsp
FRAME_IN = 0x100000
STAGE_A = 0x4100000
BANK_A = 0x4300000
BANK_B = 0x4310000
COPY = 0x56000
RUN = 0x57000
METER = 0x58000
RUN_CHAIN = 0x59000
WINDOWS = ((0xFF800000, 0x3FA0), (0xFF900000, 0x3F70), (0xE93800, 0x1000))


def load(reg, value):
    return f"{reg}.L = {value & 65535}; {reg}.H = {value >> 16};"


def copy_asm(windows=WINDOWS):
    source = ".text\n"
    for index, (addr, size) in enumerate(windows):
        source += f'''
{load('P0',addr)}
P1=R0;
CC = R1 == 0;
IF CC JUMP begin{index};
P2=P0; P0=P1; P1=P2;
begin{index}:
P2={size//4} (Z);
LSETUP(read{index}, write{index}) LC0=P2;
read{index}: R2=[P0++];
write{index}: [P1++]=R2;
R0=P1;
CC=R1==0;
IF CC JUMP next{index};
R0=P0;
next{index}: NOP;
'''
    return source + "RTS;\n"


def batch_asm():
    return f'''
.text
LINK 0;
[--SP]=(R7:4,P5:3);
P3=R0; P4=R1; R7=R2;
{load('P5',0xff800908)}
sample:
R0=[P3++]; R1=[P3++]; [P5]=R0; [P5+4]=R1;
{load('R0',0xff800720)}
{load('R1',0xff9000e8)}
{load('P1',0xffa03276)}
CALL (P1);
R0=[P5+16]; R1=[P5+20];
[P4++]=R0; [P4++]=R1;
R7+=-1;
CC=R7==0;
IF !CC JUMP sample;
(R7:4,P5:3)=[SP++];
UNLINK;
RTS;
'''


def prepare_graph(sections, rate=48000):
    """Set up the stock FX loader and the synchronous DMA backend for both probes."""
    def put(addr, data):
        for origin, section in sections.items():
            offset = addr - origin
            if 0 <= offset <= len(section) - len(data):
                section[offset:offset + len(data)] = data
                return
        raise ValueError(f"Unmapped test image address {addr:#x}")

    put(0xE93870, struct.pack("<5I", fx.WORK, 0xE93800, 0xE93CB0, fx.INDEX, fx.MODULES))
    put(0xE93888, struct.pack("<I", {44100: 0, 48000: 1}[rate]))
    put(fx.WORK, b"\0\0\1\0")
    put(0xFF803198, b"\xff" * 8)
    put(0xFF8031AA, b"\xff" * 6)
    for addr in (0xFFA08078, 0xFFA082C0, 0xFFA083A4, 0xFFA083DC, 0xFFA09BC4):
        put(addr, dsp.halfwords(0x0010))
    put(0xFFA0844C, fx.absolute_write(0xFF801F10, 0) + dsp.halfwords(0x0010))
    put(0x26A8, dsp.constant(0, 1) + dsp.halfwords(0x0010))
    put(0xFFA0340E, fx.branch_to_fixture(0xFFA0340E, 0x51000, 0x14))
    put(0xFFA034AE, fx.branch_to_fixture(0xFFA034AE, 0x51040, 0x20))
    return put


def preset(engine, number, xy, depth):
    return (
        dsp.call(0xADEE8C, number - 1) + engine.bind_factory(engine.preset(number))
        + dsp.constant(0, 516 * xy[0]) + dsp.constant(1, 516 * xy[1])
        + dsp.constant(2, 65535) + dsp.call(0xADE58E) + dsp.call(0xADE4AA, depth)
    )


def dual_audio(engine, stages, samples, chunk, assembler, objcopy):
    sections = {addr: bytearray(data) for addr, data in engine.fixture.sections.items()}
    prepare_graph(sections)
    code = dsp.constant(14, dsp.STACK - 128) + dsp.call(0xAD517C) + dsp.call(0xFFA09DB0, 12000)

    def bank(base, restore):
        return dsp.constant(1, restore) + dsp.call(COPY, base)

    # These two presets use different original slots for their long audio histories.
    # Load both before processing since the stock loader clears all five history slots.
    code += bank(BANK_B, 0) + preset(engine, *stages[0]) + bank(BANK_A, 0)
    code += bank(BANK_B, 1) + preset(engine, *stages[1]) + bank(BANK_B, 0)
    code += dsp.call(RUN_CHAIN) + dsp.readout(((METER, 4),)) + dsp.halfwords(0x6000, dsp.HALT)
    frames = len(samples) // 8
    assert frames % chunk == 0
    runner = f'''
.text
LINK 0;
[--SP]=(R7:4,P5:3);
SP += -16;
R0=SYSCFG; BITSET(R0,1); SYSCFG=R0;
{load('P3',FRAME_IN)}
{load('P4',STAGE_A)}
{load('P5',STAGE_A + len(samples))}
{load('R7',frames//chunk)}
block:
R0=CYCLES;
[SP+12]=R0;
{load('R0',BANK_A)}
R1=1 (Z);
{load('P1',COPY)}
CALL(P1);
R0=P3; R1=P4; R2={chunk} (Z);
{load('P1',RUN)}
CALL(P1);
{load('R0',BANK_A)}
R1=0 (Z);
{load('P1',COPY)}
CALL(P1);
{load('R0',BANK_B)}
R1=1 (Z);
{load('P1',COPY)}
CALL(P1);
R0=P4; R1=P5; R2={chunk} (Z);
{load('P1',RUN)}
CALL(P1);
{load('R0',BANK_B)}
R1=0 (Z);
{load('P1',COPY)}
CALL(P1);
R0=CYCLES;
R1=[SP+12];
R0=R0-R1;
{load('P0',METER)}
R1=[P0]; R0=MAX(R1,R0); [P0]=R0;
{load('P0',chunk*8)}
P3=P3+P0; P4=P4+P0; P5=P5+P0;
R7+=-1;
CC=R7==0;
IF !CC JUMP block;
{load('P1',STAGE_A)}
{load('P0',len(samples)*2)}
LSETUP(dump,emit) LC0=P0;
dump: R0=B[P1++] (Z);
emit: .short 0xf880;
SP+=16;
(R7:4,P5:3)=[SP++];
UNLINK;
RTS;
'''
    with TemporaryDirectory() as name:
        temp = Path(name)

        def assemble(source, stem):
            path = temp / f"{stem}.S"
            path.write_text(source)
            return fx.assemble(path, assembler, objcopy, temp)

        program = [
            (".entry", dsp.ENTRY, code),
            (".copy", COPY, assemble(copy_asm(), "copy")),
            (".batch", RUN, assemble(batch_asm(), "batch")),
            (".run", RUN_CHAIN, assemble(runner, "run")),
            (".meter", METER, bytes(4)),
            (".mdma", 0x51000, engine.dma),
            (".input", FRAME_IN, samples),
        ]
        elf_path = temp / "dual.elf"
        elf_path.write_bytes(dsp.make_elf(program + [(f".image{a:x}", a, b) for a, b in sections.items()]))
        cmd = [engine.sim, *dsp.SIM_OPTIONS[:-1], "--memory-region=0xffc00000,0x10000",
               "--watch-cycles-break=1000000000", str(elf_path)]
        out = subprocess.run(cmd, capture_output=True, timeout=90)
        assert out.returncode == 0, (out.returncode, out.stderr[-800:], len(out.stdout))
        assert len(out.stdout) == 2 * len(samples) + 4, len(out.stdout)
        cycles, = struct.unpack("<I", out.stdout[-4:])
        return out.stdout[:len(samples)], out.stdout[len(samples):-4], cycles


def make_input(frames):
    return fx.packed_frames(
        (int(math.sin(i * .064) * (i % 191) * 0x130000),
         int(math.sin(i * .071) * (i % 129) * 0x180000))
        if i < frames // 2 else (0, 0) for i in range(frames)
    )


def check(engine, stages, pcm, opts):
    first, second = stages
    a = engine.run(engine.preset(first[0]), pcm, xy=first[1], depth=first[2])
    b = engine.run(engine.preset(second[0]), a.pcm, xy=second[1], depth=second[2])
    chunk = opts.chunk
    actual_a, actual_b, cycles = dual_audio(engine, stages, pcm, chunk, opts.assembler, opts.objcopy)
    assert actual_a == a.pcm, "First stage disagrees with its separate reference"
    assert actual_b == b.pcm, "Second stage disagrees with its separate reference"
    assert cycles > 0
    frames = len(pcm) // 8
    a_values = struct.unpack(f"<{frames * 2}i", actual_a)
    b_values = struct.unpack(f"<{frames * 2}i", actual_b)
    changed = sum(abs(x - y) > 0x10000 for x, y in zip(a_values, b_values))
    tails = tuple(sum(value != 0 for value in stage[frames:]) for stage in (a_values, b_values))
    print(
        f"{first[0]} → {second[0]}, depths {first[2]}/{second[2]}: "
        f"{frames} frames match both references, {cycles} peak simulator cycles "
        f"per {chunk} frames (nominal budget {10752 * chunk}), "
        f"{changed} output samples changed by stage 2, "
        f"{tails[0]}/{tails[1]} nonzero samples during input silence",
        flush=True,
    )
    return actual_a, actual_b


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sim", required=True, type=Path)
    parser.add_argument("--assembler", required=True, type=Path)
    parser.add_argument("--objcopy", required=True, type=Path)
    parser.add_argument("--frames", type=int, default=32768)
    parser.add_argument("--chunk", type=int, default=128)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--check-depth", action="store_true")
    opts = parser.parse_args()
    if not 1 <= opts.chunk <= 4096 or opts.frames <= 0 or opts.frames % opts.chunk:
        parser.error("--frames must be a positive multiple of --chunk (1–4096)")

    fx.SUPPORTED_STOCK += (37,)  # QUAD St Looper, scoped to this fixture.
    engine = fx.Engine(opts.sim, opts.assembler, opts.objcopy)
    pcm = make_input(opts.frames)
    stages = ((52, (106, 116), 127), (75, (95, 32), 127))
    if opts.reverse:
        stages = stages[::-1]
    a, b = check(engine, stages, pcm, opts)
    if opts.check_depth:
        first, second = stages
        lowered_left = check(engine, ((first[0], first[1], 48), second), pcm, opts)
        lowered_right = check(engine, (first, (second[0], second[1], 64)), pcm, opts)
        assert a != lowered_left[0], "Stage 1 depth did not change its output"
        assert a == lowered_right[0] and b != lowered_right[1], "Stage 2 depth was not isolated"
        print("Each stage responds to its own FX Depth; stage 2 leaves the stage 1 output unchanged.")


if __name__ == "__main__":
    main()
