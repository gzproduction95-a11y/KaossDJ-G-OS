"""Audit T5.1 secondary FX external reads against bytes in the shipped DSP image."""
import argparse
from collections import Counter
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
from struct import iter_unpack
import sys

ROOT = Path(__file__).resolve().parents[4]
AUDIT = Path(__file__).resolve().parents[2] / 't51' / 'dspaudit'
sys.path.insert(0, str(AUDIT))

from candidate51 import candidate, isolated
from data51 import DATA as CACHED_DATA, SIZE, cached
from extract_dsp_region import extract_region
from sample import one, target

SHIPPED = ROOT / '固件交付' / 'DualDeck-T5.1' / 'DualDeck_T51_DSP.bin'
UNCACHED_DATA = 0xCC0000
FRAMES = 8
PHASES = {2: 'idle', 3: 'active wheel', 4: 'primary frozen',
          5: 'release', 6: 'idle after release'}
SCLK_PER_BLOCK = 516_096_000 / 5 / 48_000 * 4


def data_descriptors(dsp):
    table = extract_region(dsp, 2, 0xff802e24, 0x60)
    page_sizes = (0x400, 0x1000, 0x100000, 0x400000)
    for address, flags in iter_unpack('<II', table):
        if address == 0xffffffff:
            return
        length = page_sizes[(flags >> 16) & 3]
        yield address, address + length, flags


def trace(program, start, frames):
    with redirect_stdout(StringIO()):
        by_phase = one(program, frames=frames)
    results = {}
    for phase, name in PHASES.items():
        counts = Counter()
        dma_writes = 0
        dma_read_bytes = set()
        cpu_write_bytes = set()
        for pc, address, size, operation, _ in by_phase[phase]:
            if not start <= address < start + SIZE:
                continue
            addresses = range(address - start, address - start + size)
            if 0x51000 <= pc < 0x51100:
                if operation == 'w':
                    dma_writes += 1
                else:
                    dma_read_bytes.update(addresses)
            else:
                counts[operation, size] += 1
                if operation == 'w':
                    cpu_write_bytes.update(addresses)
        overlap = len(dma_read_bytes & cpu_write_bytes)
        reads = sum(count for (op, _), count in counts.items() if op == 'r')
        writes = sum(count for (op, _), count in counts.items() if op == 'w')
        if phase in (2, 3, 4, 6):
            assert all(size == 4 for _, size in counts)
        blocks = frames / 4 if phase in (2, 3, 4, 6) else 1
        print(f'{program:02} {name:18} reads={reads / blocks:7.1f} '
              f'writes={writes / blocks:7.1f} DMA writes={dma_writes} '
              f'CPU-written/DMA-read bytes={overlap}')
        results[phase] = counts, dma_writes, overlap
    reads = results[3][0]['r', 4] / (frames / 4)
    if start == UNCACHED_DATA:
        print(f'   read latency budget alone: {SCLK_PER_BLOCK / reads:.2f} SCLK/32-bit read')
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('programs', type=int, nargs='*', default=[1, 22, 52, 75, 79])
    parser.add_argument('--frames', type=int, default=FRAMES)
    args = parser.parse_args()
    if args.frames < 4 or args.frames % 4:
        parser.error('frames must be a positive multiple of four')
    shipped = SHIPPED.read_bytes()
    print('shipped DSP', sha256(shipped).hexdigest())
    descriptors = list(data_descriptors(shipped))
    for address in (UNCACHED_DATA, CACHED_DATA, 0xff906c00):
        base, limit, flags = next(item for item in descriptors if item[0] <= address < item[1])
        print(f'0x{address:08x}: 0x{base:08x}..0x{limit - 1:08x} '
              f'flags=0x{flags:x} cacheable={bool(flags & 0x1000)} write-through={bool(flags & 0x4000)}')
        assert flags & 0x11 == 0x11
    print(f'SDRAM: {SCLK_PER_BLOCK:.1f} SCLK / four samples at the nominal clocks')
    print(f'Traffic unit: one four-frame callback averaged across {args.frames} frames, '
          'release is a one-time event')
    with isolated():
        _, actual = candidate()
        assert actual.dsp == shipped == target()[1].dsp
        print('Shipped mapping, virtual CPU and synchronous DMA surrogate')
        baseline = {fx: trace(fx, UNCACHED_DATA, args.frames) for fx in args.programs}
    # layout51 restarts the linker cache between address maps.
    with isolated(), cached():
        _, alternative = target()
        assert alternative.dsp != shipped
        print('Cached DATA mapping, virtual CPU and synchronous DMA surrogate')
        for fx in args.programs:
            mapped = trace(fx, CACHED_DATA, args.frames)
            for phase in (2, 3, 4, 6):
                assert mapped[phase] == baseline[fx][phase], (fx, phase)
                assert mapped[phase][1] == 0, (fx, phase)
    print('PASS comparable callback traffic and no shadow DATA DMA writes in the tested windows')


if __name__ == '__main__':
    main()
