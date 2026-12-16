"""2.0.4 keeps the factory input table coherent on the first pad takeover."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from struct import pack_into
from unittest.mock import patch
from zlib import crc32
import build60 as prior
from build60 import base, previous, isr, dispatch, T59, V59, BIN59, BIN58

HOME=Path(__file__).resolve().parent
T60=T59.parent/'KaossDJ-G-2.0.3'
V60=(T60/'KaossDJ-G_OS203.vsb').read_bytes()
BIN60=(T60/'KaossDJ-G_DS203.bin').read_bytes()
assert sha256(V60).hexdigest()=='24a2191cf804e90245600b0054843ae4b25844279715f342068525675cf611cc'
assert sha256(BIN60).hexdigest()=='2310feea699ad0d9ff63dd4b83d212288fd0802a00de3b9b829b74531c81f47b'

@contextmanager
def use61():
    with patch.object(prior,'HOME',HOME), prior.use60():
        yield

def verify(b,c):
    base.pair.verify(V60,BIN60)
    assert c.dsp!=BIN60 and len(c.dsp)==len(BIN60)
    ctrl=base.controller.BASE
    new=b.blocks[ctrl]
    offset=c.dsp.index(new)
    print('DSP controller payload',hex(offset),len(new),'bytes')
    # Identify the record, not a toolchain-specific list offset.
    assert int.from_bytes(c.dsp[offset-12:offset-8],'little')==ctrl
    assert BIN60[offset-12:offset-8]==c.dsp[offset-12:offset-8]
    old_len=int.from_bytes(BIN60[offset-8:offset-4],'little')
    assert 0<old_len<4096 and len(new)<4096
    assert c.dsp[:base.spi.layout.SUM]==BIN60[:base.spi.layout.SUM]
    assert c.dsp[base.spi.layout.SUM+2:offset-16]==BIN60[base.spi.layout.SUM+2:offset-16]
    for data,length in ((BIN60,old_len),(c.dsp,len(new))):
        assert data[offset-16:offset]==base.spi.header(1,ctrl,length)
        assert data[offset+length+16:0x82000]==b'\xff'*(0x82000-offset-length-16)
    assert c.dsp[offset+len(new):offset+len(new)+16]==BIN60[offset+old_len:offset+old_len+16]==base.spi.FINAL
    assert c.dsp[0x82000:]==BIN60[0x82000:]
    assert base.extract_region(c.dsp,2,isr.BASE,len(dispatch()))==dispatch()
    assert not base.factory_word_sum(c.dsp)
    assert base.pair.service.differences(BIN60,c.dsp)=={0x7f000,0x81000}
    v=bytearray(V60)
    for pos,addr in ((0x8f18,0x7f000),(0x8f28,0x81000)):
        pack_into('<I',v,pos,crc32(c.dsp[addr:addr+4096]))
    pack_into('<H',v,270,0)
    pack_into('<H',v,270,-base.factory_word_sum(v[256:])&65535)
    assert bytes(v)==c.vsb
    for prior in (BIN60,BIN59,BIN58,previous.BIN57,previous.BIN56,previous.BIN55,previous.PRIOR,base.OLD,base.pair.service.FACTORY):
        base.pair.verify(c.vsb,c.dsp,prior)
    print('PASS only the Standalone controller record and checksums changed. Mixer, MCU code and factory base identical.',c.hashes)
if __name__=='__main__':
    with base.isolated():
        b,c=base.candidate()
        print(c.hashes)
        verify(b,c)
