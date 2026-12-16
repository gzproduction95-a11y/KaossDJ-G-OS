"""Measure Cortex-M4 SRAM accesses in the archived T4 emulator suites."""

from collections import Counter
from itertools import groupby
from sys import argv
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC

from check_ep0 import ControlPipe
from validate import main


RANGES = ((0x20003230, 0x2000334c), (0x20004370, 0x20004600))
RAM_START, RAM_END = 0x20002100, 0x20004a00


def watch(suites, scan=False):
    touched = Counter()
    coverage = bytearray(RAM_END-RAM_START)
    orig = ControlPipe.__init__

    def traced_init(self, *args, **kwargs):
        orig(self, *args, **kwargs)

        def record(cpu, effect, address, size, _value, _context):
            pc = cpu.reg_read(UC_ARM_REG_PC)
            touched[(pc, address, size, effect == UC_MEM_READ)] += 1

        def record_coverage(_cpu, _effect, address, size, _value, _context):
            first = max(RAM_START, address) - RAM_START
            last = min(RAM_END, address+size) - RAM_START
            if first < last:
                coverage[first:last] = b'\1' * (last-first)

        if scan:
            self.cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, record_coverage,
                              begin=RAM_START-7, end=RAM_END-1)
        else:
            for first, last in RANGES:
                self.cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, record,
                                  begin=first-7, end=last-1)

    with patch.object(ControlPipe, '__init__', traced_init):
        for suite in suites:
            if suite == 'ui':
                from test_ui import run
                run()
            else:
                main(suite)

    if scan:
        start = RAM_START
        for used, group in groupby(coverage):
            length = sum(1 for _ in group)
            if not used and length >= 128:
                print(f'ARM {start:#010x}–{start+length:#010x} (exclusive), {length} untouched bytes')
            start += length
        return

    for first, last in RANGES:
        found = [(pc, address, size, reads, count)
                 for (pc, address, size, reads), count in touched.items()
                 if address < last and address + size > first]
        print(f'ARM {first:#010x}–{last:#010x} (exclusive): {sum(row[-1] for row in found)} accesses')
        grouped = Counter()
        for pc, _, _, reads, count in found:
            grouped[pc, reads] += count
        for (pc, reads), count in sorted(grouped.items()):
            print(f'  {pc:#010x}: {"read" if reads else "write"} ×{count}')


if __name__ == '__main__':
    watch([a for a in argv[1:] if a != '--scan'] or ('mcu', 'beat', 'stress', 'ui', 'six'),
          scan='--scan' in argv)
