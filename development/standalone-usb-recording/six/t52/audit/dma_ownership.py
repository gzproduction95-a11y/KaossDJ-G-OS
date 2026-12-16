"""Locate destinations and CPU reads observed through the FX MDMA surrogate."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from io import StringIO
import sys

from candidate51 import isolated
from loader import BANK, SLOTS, TAIL
from ordered_dma import ordered_dma
from sdram_fx import AUDIT, CACHED_DATA, SIZE

sys.path.insert(0, str(AUDIT))
from data51 import cached
from sample import one


def ownership(program, frames):
    regions = [('DATA', CACHED_DATA, SIZE), ('WORK', 0xff906c00, 0x1400),
               ('TAIL', TAIL, 384000)]
    regions.extend((f'BANK{i + 1}', address, BANK) for i, address in enumerate(SLOTS))
    with redirect_stdout(StringIO()):
        by_phase = one(program, frames=frames)
    for phase in (3, 4, 5, 6):
        hits = Counter()
        reads, destinations = defaultdict(set), defaultdict(set)
        for pc, address, size, operation, value in by_phase[phase]:
            region = next((name for name, base, length in regions if base <= address < base + length), None)
            if region is None:
                continue
            addresses = range(address, address + size)
            surrogate = 0x51000 <= pc < 0x51100
            if surrogate:
                hits[region, operation] += 1
                if operation == 'w':
                    destinations[region].update(addresses)
            elif operation == 'r':
                reads[region].update(addresses)
        assert hits['DATA', 'w'] == 0, (program, phase)
        rows = sorted((region, hits[region, 'r'], hits[region, 'w'],
                       len(reads[region] & destinations[region]))
                      for region, base, length in regions if hits[region, 'r'] or hits[region, 'w'])
        print(f'{program:02} phase={phase} {rows}', flush=True)


if __name__ == '__main__':
    frames = int(sys.argv[1]) if len(sys.argv) > 1 else 64
    effects = list(map(int, sys.argv[2:])) or [1, 22, 52, 75, 79]
    print('frame count', frames, 'regions (name, DMA reads, DMA writes, DMA-written/CPU-read bytes)')
    with isolated(), cached(), ordered_dma():
        for effect in effects:
            ownership(effect, frames)
    print('PASS no DMA writes to moved DATA in the tested active and release windows')
