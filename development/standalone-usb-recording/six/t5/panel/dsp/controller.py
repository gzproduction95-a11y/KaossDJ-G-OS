"""Relocate the T5 DSP panel message and foreground job entry points."""
from pathlib import Path
import re
from struct import unpack
from dataclasses import dataclass

from extract_dsp_region import extract_region

HERE = Path(__file__).resolve().parent
BASE = 0xcd6000
LIMIT = 0xcdc000
STATE = 0xcc9100
STATE_BYTES = 144
MODE = 0xcc9014
PRIMARY_LOAD = 0xadee8c
WORKER = 0xffa0af9a
UART = 0xe9df02
SHADOW_LOAD = 0xccb000
SHADOW_XY = 0xccb010
SHADOW_STOP = 0xccb020
PRIMARY_PRIME = 0xccb040


@dataclass(frozen=True)
class Controller:
    payload: bytes
    base: int = BASE

    @property
    def uart(self):
        return self.base

    @property
    def worker(self):
        return self.base + 4

    @property
    def stock_load(self):
        return self.base + 8


def assemble(primary_loader, *, base=BASE, state=STATE, mode=MODE,
             shadow_load=SHADOW_LOAD, shadow_xy=SHADOW_XY, shadow_stop=SHADOW_STOP,
             primary_prime=PRIMARY_PRIME, source=None, assembler=None):
    if assembler is None:
        from side import asm as assembler
    args = dict(STATE=state, MAILBOX=state + 0x40, MODE=mode, PRIMARY_LOADER=primary_loader,
                SHADOW_LOAD=shadow_load, SHADOW_XY=shadow_xy, SHADOW_STOP=shadow_stop,
                PRIMARY_PRIME=primary_prime)
    if source is None:
        source = (HERE / 'controller.S').read_text()
    offsets = dict(re.findall(r'^\.equ (\w+), (\d+)$', source, flags=re.M))
    # The Blackfin assembler accepts only literal byte-store offsets.
    source = re.sub(r'(\bP[0-5]\+)([A-Z_]+)(?=\])',
                    lambda match: match[1] + offsets[match[2]], source)
    source = re.sub(r'\b(' + '|'.join(args) + r')\b',
                    lambda match: f'{args[match[0]]:#x}', source)
    code = assembler(source)
    assert base + len(code) <= LIMIT and len(code) % 4 == 0
    return Controller(code, base)


def _jump(target):
    from side import asm
    return asm(f'.text\nP1.L={target & 0xffff}; P1.H={target >> 16}; JUMP(P1); NOP;\n')


def patch(raw):
    from side import direct_jump, replace
    previous = extract_region(raw, 2, PRIMARY_LOAD, 4)
    op, low = unpack('<2H', previous)
    assert op & 0xff00 == 0xe200, previous.hex()
    displacement = (op << 16 | low) & 0xffffff
    if displacement & 0x800000:
        displacement -= 0x1000000
    stock_loader = PRIMARY_LOAD + 2 * displacement
    assert 0xe79100 <= stock_loader < 0xe79c00
    ctl = assemble(stock_loader)
    replace(raw, UART, bytes.fromhex('00e80000'), direct_jump(UART, ctl.uart))
    replace(raw, WORKER, bytes.fromhex('00e80800f5bd283221e15000'), _jump(ctl.worker))
    replace(raw, PRIMARY_LOAD, previous, direct_jump(PRIMARY_LOAD, ctl.stock_load))
    return {ctl.base: ctl.payload, STATE: STATE_BYTES}
