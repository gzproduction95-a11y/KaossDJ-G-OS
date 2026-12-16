"""In-place T5 automatic BPM confirmation. Run with t5/control/env.sh."""
from hashlib import sha256
from pathlib import Path
from struct import pack_into
from functools import lru_cache

HERE = Path(__file__).resolve().parent
T5 = HERE.parents[3]/'固件交付/DualDeck-T5/KaossDJ_1.06_DualDeck_T5.vsb'
ORIGIN = 0xA3CC
RANGES = ((0xA440,0xA4DA), (0xA7F8,0xA814))
ANCHORS = ((0xA3CE,0xA440),(0xA6FC,0xA700),(0xA760,0xA764),(0xA7B2,0xA7F8),
           (0xA818,0xA83C),(0xA856,0xA858),(0xD652,0xD65E),(0xFAA6,0xFAAC))

@lru_cache(maxsize=1)
def _renderer():
    from check_recording import assemble
    code = assemble(HERE/'bpm.S')
    if len(code) != 0xA858-ORIGIN or code[-2:] != bytes.fromhex('7047'):
        raise ValueError('Unexpected display image layout')
    return code

def patch(vsb: bytes) -> bytes:
    """Patch a T5-compatible image. No hardware access or package writes."""
    from inspect_spi_dump import factory_word_sum
    original = T5.read_bytes()
    if sha256(original).hexdigest()!='ec553330466f71f527249df0261fc1a0fbd4587bb134b32bf2348a00e7b1bb75':
        raise ValueError('Unexpected T5 reference image')
    if len(vsb) != len(original) or vsb[:256] != original[:256]:
        raise ValueError('Expected T5-compatible VSB')
    code = _renderer()
    out = bytearray(vsb)
    for start, end in ANCHORS+RANGES:
        s = slice(start-0x4f00, end-0x4f00)
        if original[s] != vsb[s]:
            raise ValueError(f'Unexpected T5 preimage at {start:#06x}..{end-1:#06x}')
    for start, end in RANGES:
        out[start-0x4f00:end-0x4f00] = code[start-ORIGIN:end-ORIGIN]
    pack_into('<H',out,270,0)
    pack_into('<H',out,270,-factory_word_sum(out[256:])&65535)
    if len(out)!=len(vsb) or factory_word_sum(out[256:]):
        raise ValueError('Invalid T5.1 checksum')
    return bytes(out)
