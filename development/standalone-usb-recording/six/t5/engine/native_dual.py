"""Run two independent native five-slot KAOSS DJ effects in the Standalone callback."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / '效果器分析' / '效果引擎'))

import fx_lab as fx
import check_dual_factory as factory
import check_dual_realtime as realtime
import fast_graph
from check_dsp_trace_rx import DESCS, SLOTS

dsp = fx.dsp
DATA, WORK = realtime.DATA, realtime.WORK
HISTORY, SLOT_SIZE = realtime.HISTORY, realtime.SLOT_SIZE
MIX = 0xFFA03276
HISTORY_A = 0x06500000       # Isolated simulator memory; no target RAM claim.
TAIL_A = HISTORY_A + 5 * SLOT_SIZE
DATA_A = 0x064003C0 - 0x3C0
WORK_A = DATA_A + 0x4000
BANK = 0x06A00000
COPY_B = 0x56000
COPY_A = 0x57000
REBASE = 0x5A000
HOOK = 0x5B000
TABLE = 0x5C000
DMA_TOTALS = 0x5D000
DMA_PEAKS = 0x5D020
FAST_GRAPH = 0x5E000
A_WINDOWS = ((DATA + 0x3C0, 0x27E8 - 0x3C0), (WORK + 0x80, 0x13B0 - 0x80))
DEFAULT_TOOLS = (
    '/private/tmp/kaoss-gdb-sim.9xq0c4pa/run-target-signext',
    '/private/tmp/kaoss-gdb-sim.9xq0c4pa/gas-build/gas/as-new',
    '/private/tmp/kaoss-bfin.WC3WNCzc/obj/binutils/objcopy',
)


def tool_paths():
    return (Path(os.environ.get(key, path))
            for key, path in zip(('KDJ_SIM', 'KDJ_AS', 'KDJ_OBJCOPY'), DEFAULT_TOOLS))


def modules(engine, number):
    recipe = engine.preset(number)
    return tuple(recipe[fx.FIRST + i * fx.STRIDE] for i in range(5))


def assemble(engine, source, name, directory):
    path = directory / f'{name}.S'
    path.write_text(source)
    return fx.assemble(path, engine.assembler, engine.objcopy, directory)


def copy_first_asm():
    load = factory.load
    out = ['.text']
    for index, ((src, size), dst) in enumerate(zip(A_WINDOWS, (DATA_A + 0x3C0, WORK_A + 0x80))):
        out.extend((load('P0', src), load('P1', dst), load('P2', size // 4),
                    f'LSETUP(first{index}, last{index}) LC0=P2;',
                    f'first{index}: R0=[P0++];', f'last{index}: [P1++]=R0;'))
    return '\n'.join((*out, 'RTS;', ''))


# Per-module pointers in the native coefficient and runtime blocks. Each
# parameter block is 600 bytes and each runtime block is 520 bytes.
MODULE_POINTERS = {
    2: ((0x24, 0x3C, 0x5C), ()),
    9: ((0x24, 0x4C, 0x70, 0x74), (0x6C, 0x74, 0x7C, 0x84)),
    18: ((0x00, 0x04, 0x08, 0x40, 0x44, 0x48), ()),
    22: ((0x2C, 0x30), ()),
    23: ((0x38, 0x3C), ()),
    28: ((0xA4, 0xA8, 0xB0, 0xB4, 0xBC, 0xC0, 0xC8, 0xCC, 0xD4, 0xD8,
          0xE8, 0xEC, 0xF0, 0xF4, 0x104, 0x108, 0x10C, 0x110,
          0x120, 0x124, 0x128, 0x12C, 0x13C, 0x140, 0x144, 0x148), ()),
    33: ((0x34, 0x3C, 0x40, 0x44, 0x4C, 0x50, 0x54, 0x5C, 0x60, 0x6C,
          0x74, 0x7C, 0x84, 0x8C, 0x94), tuple(range(0x68, 0x84, 4))),
    35: ((0x80, 0x9C, 0xA0, 0xA4, 0xA8), ()),
    37: ((), tuple(range(0x30, 0x48, 4))),
}


def offsets_for(engine, number):
    baseline = set(realtime.pointer_offsets(52)) & set(realtime.pointer_offsets(75))
    work_delta = realtime.A_WORK - realtime.A_DATA
    fields = {value for value in baseline if value < work_delta + 0x80}
    fields.update(WORK_A - DATA_A + value - work_delta
                  for value in baseline if value >= work_delta + 0x80)
    for index, module in enumerate(modules(engine, number)):
        data, work = MODULE_POINTERS.get(module, ((), ()))
        fields.update(0x11A4 + 600 * index + offset for offset in data)
        fields.update(WORK_A - DATA_A + 0x368 + 520 * index + offset for offset in work)
    if 35 in modules(engine, number):
        fields.update((0xB3C, 0xB40))
    return sorted(fields)


def rebase_asm(count):
    load = factory.load
    return f'''
.text
{load('P3', DATA_A)}
{load('P2', TABLE)}
{load('R0', DATA + 0x3C0)}
{load('R1', WORK + 0x80)}
{load('R2', DATA_A + 0x3C0)}
{load('R3', WORK_A + 0x80)}
{load('P1', count)}
{load('R4', A_WINDOWS[0][1])}
{load('R7', A_WINDOWS[1][1])}
LSETUP(nextword, finish) LC0=P1;
nextword:
R5=W[P2++] (Z);
P0=R5; P0=P0+P3;
R5=[P0]; R6=R5-R0;
CC=R6<R4 (IU); IF !CC JUMP work;
R5=R6+R2; JUMP finish;
work:
R6=R5-R1; CC=R6<R7 (IU); IF !CC JUMP finish;
R5=R6+R3;
finish: [P0]=R5;
RTS;
'''


def hook_asm(first_graph=MIX):
    load = factory.load
    return f'''
.text
LINK 12;
{load('P0', DATA + 0x908)}
{load('P1', DATA_A + 0x908)}
R0=[P0]; R1=[P0+4];
[P1]=R0; [P1+4]=R1;
{load('P0', factory.METER + 4)}
P2=[P0];
[P2++]=R0; [P2++]=R1;
[P0]=P2;
{load('R0', DATA_A + 0x720)}
{load('R1', WORK_A + 0xE8)}
{load('P1', first_graph)}
CALL(P1);
{load('P0', DATA + 0x908)}
{load('P1', DATA_A + 0x908)}
R0=[P1+16]; R1=[P1+20];
[P0]=R0; [P0+4]=R1;
{load('P0', factory.METER + 4)}
P2=[P0];
[P2++]=R0; [P2++]=R1;
[P0]=P2;
{load('R0', DATA + 0x720)}
{load('R1', WORK + 0xE8)}
{load('P1', MIX)}
CALL(P1);
UNLINK;
RTS;
'''


def prune_release_lists():
    """Retain the graph's tail and the original Standalone deck tail transfers."""
    code = b''
    for start, flags in ((0x3C0, 0x10005), (0x570, 0x10007)):
        code += fx.absolute_write(DATA_A + start + 12, DATA_A + start + 8 * 12)
        code += fx.absolute_write(DATA_A + start + 11 * 12 + 8, flags)
        code += fx.absolute_write(DATA + start + 27 * 12 + 8, flags)
    return code


def synchronous_dma_profile():
    """Meter body time, descriptor count and halfword count inside the model."""
    load = factory.load
    source = (fx.LAB.parent / 'dub_echo_mdma.S').read_text()
    source = source.replace('copy_descriptors:\n',
                            'copy_descriptors:\n R4=CYCLES; R2=0; R3=0;\n')
    source = source.replace(' P4 = R0;\n', ' R2=R2+R0; R3+=1; P4 = R0;\n')
    source = source.replace('done:\n RTS;', f"""done:
 R5=CYCLES; R5=R5-R4;
 {load('P4', DMA_TOTALS)}
 R4=[P4]; R4=R4+R5; [P4++]=R4;
 R4=[P4]; R4=R4+R3; [P4++]=R4;
 R4=[P4]; R4=R4+R2; [P4++]=R4;
 RTS;""")
    return source


def profiled_runner(size, events=''):
    load = factory.load
    source = realtime.runner_asm(size, events)
    initialize = f'''{load('P0', DMA_TOTALS)}
R0=0; [P0++]=R0; [P0++]=R0; [P0]=R0;
'''
    source = source.replace('block:\n', 'block:\n' + initialize, 1)
    meter = f'''{load('P0', DMA_TOTALS)}
R1=[P0++]; R1=R0-R1;
{load('P1', DMA_PEAKS)}
R2=[P1]; R2=MAX(R1,R2); [P1++]=R2;
.rept 2
R1=[P0++]; R2=[P1]; R2=MAX(R1,R2); [P1++]=R2;
.endr'''
    return source.replace('R0=R0-R1;', 'R0=R0-R1;\n' + meter, 1)


def run(engine, sections, code, program, frames, expected, profile_dma=False):
    assert dsp.ENTRY + len(code) < dsp.STACK - 1024
    with TemporaryDirectory(prefix='kdj-t5-audio-') as name:
        directory = Path(name)
        elf = directory / 'fx.elf'
        program_sections = [(f'.{label}', addr, assemble(engine, source, label, directory))
                            for label, (addr, source) in program.items()]
        dma = (assemble(engine, synchronous_dma_profile(), 'profile_dma', directory)
               if profile_dma else engine.dma)
        elf.write_bytes(dsp.make_elf(
            [('.entry', dsp.ENTRY, code), ('.mdma', 0x51000, dma)] +
            program_sections + [(f'.section{addr:x}', addr, data) for addr, data in sections.items()]))
        limit = 100_000_000 + frames * 28_000
        cmd = [engine.sim, *dsp.SIM_OPTIONS[:-1], '--memory-region=0xffc00000,0x10000',
               f'--watch-cycles-break={limit}', str(elf)]
        result = subprocess.run(cmd, capture_output=True, timeout=360)
    if result.returncode or len(result.stdout) != expected:
        raise RuntimeError(f'Blackfin exit {result.returncode}, {len(result.stdout)}/{expected} bytes, '
                           f'{result.stderr[-400:]!r}')
    return result.stdout


def image_for(engine):
    image = {addr: bytearray(section) for addr, section in engine.fixture.sections.items()}
    image[4] = bytearray(engine.region(4, 0x3100 - 4))
    del image[0x2000]
    return image


def setup_standalone(engine, rate):
    image = image_for(engine)
    _, setup, mixed = dsp.initialize(image, dsp.SILENCE, dsp.SILENCE, 3, 127, False, None)
    for addr in (DATA, WORK):
        image[addr] = mixed[addr]
    put = factory.prepare_graph(image, rate)
    put(dsp.OBJECT + 16, struct.pack('<3I', DATA + 0x720, WORK + 0xE8, DATA + 0x908))
    code = dsp.constant(14, dsp.STACK - 128) + dsp.call(0xEA0858) + dsp.call(0x26BC, DATA)
    for address in (0xAD517C, 0xADEBDA, 0xE9D880, 0xFFA0BB62, 0xFFA0BBD6, 0xFFA0BED4, 0xFFA0BD68):
        code += dsp.call(address)
    code += setup
    for slot, desc in zip(SLOTS, DESCS):
        code += fx.absolute_write(slot, desc + 32)
    code += dsp.call(0xFFA09DB0, 12000)
    return image, put, code


def independent(engine, stage, pcm, rate, events=()):
    """Render a single unmodified factory FX core after the same native boot setup."""
    image, _, code = setup_standalone(engine, rate)
    image[realtime.INPUT] = pcm
    frames = len(pcm) // 8
    code += factory.preset(engine, *stage)
    current = 0
    for end, x, y, pressure in (*events, (frames, 0, 0, 0)):
        assert current < end <= frames
        code += dsp.constant(1, realtime.TRACE + 8 * current)
        code += dsp.constant(2, end - current)
        code += dsp.call(factory.RUN, realtime.INPUT + 8 * current)
        if end < frames:
            code += dsp.constant(0, 516 * x) + dsp.constant(1, 516 * y)
            code += dsp.constant(2, pressure) + dsp.call(0xADE58E)
        current = end
    load = factory.load
    dump = f""" .text
{load('P0', realtime.TRACE)}
{load('P1', len(pcm))}
LSETUP(read, emit) LC0=P1;
read: R0=B[P0++] (Z);
emit: OUTC R0;
RTS;
"""
    code += dsp.call(factory.RUN_CHAIN) + dsp.halfwords(0x6000, dsp.HALT)
    routines = {'run': (factory.RUN, factory.batch_asm()),
                'dump': (factory.RUN_CHAIN, dump)}
    return run(engine, image, code, routines, frames, len(pcm))


def compare_bytes(number, actual, oracle):
    if actual == oracle:
        return
    index = next((i for i, (a, b) in enumerate(zip(actual, oracle)) if a != b),
                 min(len(actual), len(oracle))) & ~7
    raise AssertionError(f'preset {number}, frame {index // 8}: '
                         f'{actual[index:index + 16].hex()} != {oracle[index:index + 16].hex()}')


def setup_native(engine):
    fx.SUPPORTED_STOCK = tuple(range(44))
    _, assembler, objcopy = tool_paths()
    engine.assembler = assembler
    engine.objcopy = objcopy


def simulated_fast_graph(engine, location, **options):
    with TemporaryDirectory(prefix='kdj-t5-fast-') as tmp:
        def compile_patch(source):
            return assemble(engine, source, 'fast_patch', Path(tmp))

        kernel = bytearray(fast_graph.build(engine.stock, compile_patch, **options))
    for site, destination, span in ((0xFFA0340E, 0x51000, 20), (0xFFA034AE, 0x51040, 32)):
        relative = site - MIX
        kernel[relative:relative + span] = fx.branch_to_fixture(
            location + relative, destination, span)
    return kernel


def render(engine, stages, samples, rate, *, prune=True, profile_dma=False, fast=False, three=False):
    frame_bytes = len(samples)
    assert frame_bytes % 32 == 0
    image, put, code = setup_standalone(engine, rate)
    assert engine.region(0xE9E618, 8) == dsp.constant(9, MIX)
    put(0xE9E618, dsp.constant(9, HOOK))
    put(0xADEA46, dsp.halfwords(0x3002, 0))
    put(0xADE9C0, dsp.constant(9, WORK + 0xD90 + 12) + dsp.halfwords(0x910E, 0))
    if fast or three:
        if three:
            assert modules(engine, stages[0][0])[3:] == (1, 1)
        image[FAST_GRAPH] = simulated_fast_graph(engine, FAST_GRAPH, disable_shapers=fast,
                                                 three_slots=three)
    fields = offsets_for(engine, stages[0][0])
    image.update({
        TABLE: struct.pack(f'<{len(fields)}H', *fields),
        factory.METER: struct.pack('<2I', 0, realtime.TRACE),
        realtime.INPUT: samples,
    })
    copy = dsp.constant(1, 0) + dsp.call(COPY_B, BANK)
    restore = dsp.constant(1, 1) + dsp.call(COPY_B, BANK)
    code += copy
    for index in range(5):
        code += fx.absolute_write(WORK + 0xD90 + 40 * index + 12, HISTORY_A + SLOT_SIZE * index)
    code += factory.preset(engine, *stages[0])
    code += dsp.call(COPY_A) + dsp.call(REBASE)
    for addr in (DATA_A + 0xB04, DATA_A + 0x1D94, WORK_A + 0xE88):
        code += fx.absolute_write(addr, TAIL_A)
        code += fx.absolute_write(addr + 4, TAIL_A + 192000)
    code += restore + factory.preset(engine, *stages[1])
    if prune:
        code += prune_release_lists()
    code += dsp.call(factory.RUN_CHAIN) + dsp.readout(((factory.METER, 8),))
    if profile_dma:
        image.update({DMA_TOTALS: bytes(12), DMA_PEAKS: bytes(12)})
        code += dsp.readout(((DMA_PEAKS, 12),))
    code += dsp.halfwords(0x6000, dsp.HALT)
    sections = {
        'copy_original': (COPY_B, factory.copy_asm()),
        'copy_first': (COPY_A, copy_first_asm()),
        'rebase_first': (REBASE, rebase_asm(len(fields))),
        'hook': (HOOK, hook_asm(FAST_GRAPH if fast or three else MIX)),
        'run': (factory.RUN_CHAIN, profiled_runner(frame_bytes) if profile_dma
                else realtime.runner_asm(frame_bytes, '')),
    }
    out = run(engine, image, code, sections, frame_bytes // 8,
              frame_bytes * 4 + (20 if profile_dma else 8), profile_dma)
    peak, end = struct.unpack_from('<II', out, frame_bytes * 4)
    metrics = struct.unpack_from('<III', out, frame_bytes * 4 + 8) if profile_dma else None
    assert end == realtime.TRACE + 2 * frame_bytes
    words = out[:2 * frame_bytes]
    source = b''.join(words[i:i + 8] for i in range(0, len(words), 16))
    first = b''.join(words[i + 8:i + 16] for i in range(0, len(words), 16))
    second = out[2 * frame_bytes:3 * frame_bytes]
    return source, first, second, peak, metrics


def check(engine, stages, frames, rate, **options):
    pcm = factory.make_input(frames)
    source, a, b, peak, metrics = render(engine, stages, pcm, rate, **options)
    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks = [pool.submit(independent, engine, stage, input_pcm, rate)
                 for stage, input_pcm in zip(stages, (source, a))]
        for (number, _, _), samples, task in zip(stages, (a, b), tasks):
            compare_bytes(number, samples, task.result())
    counts = tuple(sum(value != 0 for value, in struct.iter_unpack('<i', x)) for x in (a, b))
    print(f'{stages[0][0]} → {stages[1][0]}, {rate} Hz: {frames} stereo frames in both stages, '
          f'nonzero samples {counts}, SPORT0 = Master, {peak}/{516096000 * 4 // rate} peak model cycles', flush=True)
    if metrics:
        print(f'Profile maxima per four frames: {metrics[0]} cycles outside the measured DMA body, '
              f'{metrics[1]} descriptor transfers, {metrics[2]} halfwords', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pair', nargs=2, type=int, default=(79, 79), choices=range(1, 121))
    parser.add_argument('--frames', type=int, default=4096)
    parser.add_argument('--rate', type=int, choices=(44100, 48000), default=48000)
    parser.add_argument('--depth', nargs=2, type=int, default=(127, 127))
    parser.add_argument('--xy', nargs=4, type=int, default=(106, 116, 95, 32))
    parser.add_argument('--full-dma', action='store_true')
    parser.add_argument('--profile-dma', action='store_true')
    parser.add_argument('--fast', action='store_true')
    parser.add_argument('--three', action='store_true')
    args = parser.parse_args()
    if not 128 <= args.frames <= 288000 or args.frames % 16:
        parser.error('--frames must be a multiple of 16 from 128 to 288000')
    if any(not 0 <= n <= 127 for n in (*args.depth, *args.xy)):
        parser.error('--xy and --depth accept values from 0 to 127')
    sim, assembler, objcopy = tool_paths()
    engine = fx.Engine(sim, assembler, objcopy)
    setup_native(engine)
    stages = tuple(zip(args.pair, (args.xy[:2], args.xy[2:]), args.depth))
    check(engine, stages, args.frames, args.rate, prune=not args.full_dma, profile_dma=args.profile_dma, fast=args.fast, three=args.three)


if __name__ == '__main__':
    main()
