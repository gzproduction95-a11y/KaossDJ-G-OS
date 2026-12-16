"""2.0.3. The DSP controller owns a single resident graph, including its tail."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from shutil import copy2
from struct import pack_into
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zlib import crc32
from build59 import base, previous, isr, dispatch, use59, BIN58, V58, T58

HOME = Path(__file__).resolve().parent
T59 = T58.parent / 'KaossDJ-G-2.0.2'
V59 = (T59/'KaossDJ-G_OS202.vsb').read_bytes()
BIN59 = (T59/'KaossDJ-G_DS202.bin').read_bytes()
assert sha256(V59).hexdigest()=='378bbead85e117c37b83ec6eda17a64eb99203b35054ea5607ea3a90768d6215'
assert sha256(BIN59).hexdigest()=='94bf56d3a7c59a5b6815429e88ec9ba96835bfbcf0e0c0db20bfef2bd77c00e5'

@contextmanager
def use60():
    with use59(), TemporaryDirectory() as tmp:
        root=Path(tmp)
        for f in ('panel.c','guard.S','gates.S','pages.S','probe.S'):
            copy2(previous.HOME/f,root/f)
        copy2(HOME/'controller.S',root/'controller.S')
        with patch.object(base,'HOME',root):
            yield

def verify(b,c):
    base.pair.verify(V59,BIN59)
    assert c.dsp!=BIN59 and len(c.dsp)==len(BIN59)
    ctrl=base.controller.BASE
    new=b.blocks[ctrl]
    offset=c.dsp.index(new)
    print('DSP controller payload',hex(offset),len(new),'bytes')
    # Identify the record, not a toolchain-specific list offset.
    assert int.from_bytes(c.dsp[offset-12:offset-8],'little')==ctrl
    assert BIN59[offset-12:offset-8]==c.dsp[offset-12:offset-8]
    old_len=int.from_bytes(BIN59[offset-8:offset-4],'little')
    assert 0<old_len<4096 and len(new)<4096
    assert c.dsp[:base.spi.layout.SUM]==BIN59[:base.spi.layout.SUM]
    assert c.dsp[base.spi.layout.SUM+2:offset-16]==BIN59[base.spi.layout.SUM+2:offset-16]
    for data,length in ((BIN59,old_len),(c.dsp,len(new))):
        assert data[offset-16:offset]==base.spi.header(1,ctrl,length)
        assert data[offset+length+16:0x82000]==b'\xff'*(0x82000-offset-length-16)
    assert c.dsp[offset+len(new):offset+len(new)+16]==BIN59[offset+old_len:offset+old_len+16]==base.spi.FINAL
    assert c.dsp[0x82000:]==BIN59[0x82000:]
    assert base.extract_region(c.dsp,2,isr.BASE,len(dispatch()))==dispatch()
    assert not base.factory_word_sum(c.dsp)
    assert base.pair.service.differences(BIN59,c.dsp)=={0x7f000,0x81000}
    v=bytearray(V59)
    for pos,addr in ((0x8f18,0x7f000),(0x8f28,0x81000)):
        pack_into('<I',v,pos,crc32(c.dsp[addr:addr+4096]))
    pack_into('<H',v,270,0)
    pack_into('<H',v,270,-base.factory_word_sum(v[256:])&65535)
    assert bytes(v)==c.vsb
    for prior in (BIN59,BIN58,previous.BIN57,previous.BIN56,previous.BIN55,previous.PRIOR,base.OLD,base.pair.service.FACTORY):
        base.pair.verify(c.vsb,c.dsp,prior)
    print('PASS only the Standalone controller record and checksums changed. Mixer, MCU code and factory base identical.',c.hashes)
if __name__=='__main__':
    with base.isolated():
        b,c=base.candidate()
        print(c.hashes)
        verify(b,c)
