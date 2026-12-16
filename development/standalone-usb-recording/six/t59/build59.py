"""2.0.2. Only change the Standalone DSP sample dispatch, never the native loader."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
from dispatch59 import dispatch_source
import build58 as previous
from build58 import base, history, isr

HOME = Path(__file__).resolve().parent
T58 = previous.T57.parent / 'KaossDJ-G-2.0.1-Release'
V58 = next(T58.glob('*.vsb')).read_bytes()
BIN58 = next(T58.glob('*.bin')).read_bytes()
assert sha256(V58).hexdigest() == 'e201b221e21bbdbfc710c4175020133aab53118ff5bdaad00463b10693bb6176'
assert sha256(BIN58).hexdigest() == '27ad846b8b5cf89fba6e7b9799bfa9256429a3a9878b1c2867cbb60fc7819883'
dispatch58 = previous.dispatch

def dispatch():
    return isr.asm(dispatch_source(isr, history))


@contextmanager
def use59():
    with patch.object(previous, 'dispatch', dispatch), previous.use58():
        yield

def verify(c):
    old, new = dispatch58(), dispatch()
    assert old != new and len(old) == len(new) == 200
    assert old[:4] == new[:4] and old[28:] == new[28:]
    assert old[18:28] == new[4:14] and old[4:16] == new[14:26]
    for image, fn in ((BIN58, old), (c.dsp, new)):
        assert base.extract_region(image,2,isr.BASE,len(fn)) == fn
        assert image.count(fn)==1
    delta = [i for i,(x,y) in enumerate(zip(BIN58,c.dsp)) if x!=y]
    start = BIN58.index(old)
    assert len(c.dsp)==len(BIN58) and all(
        i in (0x7fffe,0x7ffff) or start+4 <= i < start+28 for i in delta
    ),list(map(hex,delta))
    print('2.0.1 -> 2.0.2 DSP bytes changed',len(delta),list(map(hex,delta)))
    print('2.0.1 -> 2.0.2 VSB bytes changed',sum(x!=y for x,y in zip(V58,c.vsb)))
    # Rebuild both directions of the maintenance checksum table. MCU code must match.
    from zlib import crc32
    from struct import pack_into
    v = bytearray(V58)
    base.pair.verify(V58, BIN58)
    for pos, address in ((0x8f18,0x7f000), (0x8f28,0x81000)):
        pack_into('<I', v, pos, crc32(c.dsp[address:address+4096]))
    pack_into('<H', v, 270, 0)
    pack_into('<H', v, 270, -base.factory_word_sum(v[256:]) & 65535)
    assert bytes(v) == c.vsb
    assert base.pair.service.differences(BIN58,c.dsp) == {0x7f000,0x81000}
    assert c.hashes[:2] == ('378bbead85e117c37b83ec6eda17a64eb99203b35054ea5607ea3a90768d6215',
                           '94bf56d3a7c59a5b6815429e88ec9ba96835bfbcf0e0c0db20bfef2bd77c00e5')
    base.pair.verify(c.vsb,c.dsp,BIN58)
    previous.verify(c)
    print('PASS MCU code unchanged except paired checksums, Standalone dispatcher order and DSP checksum only',c.hashes)
if __name__ == '__main__':
    with use59(), base.isolated():
        b,c=base.candidate()
        print(c.hashes)
        verify(c)
