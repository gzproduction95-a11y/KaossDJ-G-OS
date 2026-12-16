"""Reuse the 5.4 linker. Only the host assignment handler and its capability tag change."""
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from hashlib import sha256
import build54 as base
HOME=Path(__file__).resolve().parent
T54=base.T53.parent/'DualDeck-T5.4'
PRIOR=next(T54.glob('*.bin')).read_bytes()
V54=next(T54.glob('*.vsb')).read_bytes()
assert sha256(PRIOR).hexdigest()=='8ece01d0a81050192adad1581a5ff435f560c50982448ad18eead50d27825ff2'
assert sha256(V54).hexdigest()=='559f5f4654ee4a363fda8bb67016e7c033af1cc823109e291998cb92e53fa995'
original_boot=base.boot
assemble=base.assemble
def boot55(v,event):
    def assemble55(path,*args,**kwargs):
        return assemble(HOME/'pages.S' if path==base.HOME/'pages.S' else path,*args,**kwargs)
    with patch.object(base,'assemble',assemble55):
        vsb,body=original_boot(v,event)
    # prev[0] is the unused end-of-list sentinel. Sources 1..9 alone index prev[].
    assert len(body)==1664 and body[1612+18]==0
    data=bytearray(body)
    data[1612+18]=0x55
    return vsb,bytes(data)
@contextmanager
def use55():
    with patch.object(base,'boot',boot55):
        yield
def verify(c):
    changes=base.pair.service.differences(PRIOR,c.dsp)
    dif=[i for i,(x,y) in enumerate(zip(PRIOR,c.dsp)) if x!=y]
    vs=[i+0x4f00 for i,(x,y) in enumerate(zip(V54,c.vsb)) if x!=y]
    print('changed NOR sectors',list(map(hex,sorted(changes))),'diff',len(dif),hex(min(dif)),hex(max(dif)))
    print('VSB delta',len(vs),list(map(hex,vs))[:36])
    assert len(c.dsp)==len(PRIOR) and len(c.vsb)==len(V54)
    a=base.spi.ARM_OVERLAY_START
    chk=base.spi.layout.SUM
    assert chk==0x7fffe and not base.factory_word_sum(c.dsp)
    assert all(a<=i<a+1664 or chk<=i<chk+2 for i in dif)
    assert all(i in {0x500e,0x500f} or any(k<=i<k+4 for k in (0xd344,0xde18,0xe0e0)) for i in vs)
    assert c.dsp[a+1630]==0x55
    assert not any(0x5000<=i<0x500e for i in vs)
    for source in (PRIOR,base.OLD):base.pair.verify(c.vsb,c.dsp,source)
    print('PASS DSP executable, factory audio paths, outside MCU overlay only BIN checksum changed')
if __name__=='__main__':
    with base.isolated():
        b,c=base.candidate()
        print(c.hashes)
        verify(c)
