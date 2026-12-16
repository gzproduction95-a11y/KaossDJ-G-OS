"""T4 reproducible offline build from the pinned T3.3 pair and boot archive."""
import sys
from pathlib import Path
from functools import lru_cache
from hashlib import sha256
from zlib import crc32
from struct import pack,pack_into
from candidate import ROOT,base,assemble,thumb_branch,APP_ADDRESS
from side import call,direct_jump,asm,replace
from extract_dsp_region import extract_region
from storage import layout,service
from btt import integrate as tempo
from fx import integrate as dual
from inspect_spi_dump import factory_word_sum
from importlib.util import spec_from_file_location,module_from_spec
from check_recording import assemble as arm

HERE=Path(__file__).resolve().parent
MIX=0xe9eb6e
PROBE=0xe7a000
STATE=0xe7aa00
PROG=0xe79100
PROBE_CMD=PROBE
def build_probe(raw):
    code=bytearray(asm((HERE/'probe.S').read_text()))
    for n,t in [(1,0xe7f100),(2,0xe9e63e),(3,0xe7fd5a)]:
        mark=pack('<HH',0xdead,n)
        assert code.count(mark)==1
        i=code.index(mark)
        code[i:i+4]=(call if n==2 else direct_jump)(PROBE+i,t)
    assert len(code)<=STATE-PROBE
    for a,orig,new in [(0xe9eb62,0xe7f100,PROBE+2),(MIX,0xe9e63e,PROBE+4)]:
        replace(raw,a,call(a,orig),call(a,new))
    t,a=0xe7f258,0xe7fd58
    replace(raw,t,bytes.fromhex('51a0d0a0'),direct_jump(t,PROBE+6))
    replace(raw,a,bytes.fromhex('40a1'),pack('<H',0x2000|((t-a)//2&0xfff)))
    return bytes(code)

def ui_patch(v,s,ipl):
    data=bytearray(v)
    def edit(a,expected,value):
        j=a-APP_ADDRESS+256
        assert len(value)==len(expected) and data[j:j+len(value)]==expected,hex(a)
        data[j:j+len(value)]=value
    ui=arm(HERE/'ui.S')
    assert len(ui)==68 and ui[32:36]==bytes(4)
    for a,off,b in ((0xe26c,0,0x4294),(0xe290,36,0x42b8)):
        edit(a,ipl[b:b+36],thumb_branch(a,b)+ui[off:off+32])
    # Decrement is already bounded. Keep both endpoints and wrap unchanged.
    edit(0x6cfe,b'\x02\xe0',b'\x13\xe0')
    edit(0x6d04,bytes.fromhex('401c00b2'),thumb_branch(0x6d04,0xe270))
    ep=arm(HERE/'monitor.S')
    assert len(ep)==192
    edit(0xf21c,arm(HERE.parent/'pulse.S').ljust(192,b'\0'),ep)
    edit(0xf580,pack('<I',0xead5),pack('<I',0xf21d))
    def movw(val):
        return bytes([0x40 | (val>>12) & 15,0xf2 | ((val>>11)&1)<<2,val&255,(val>>8&7)<<4])
    old=movw(0xe165)+b'\x80\x47'
    assert s.count(old)==1
    s2=s.replace(old,movw(0xf2bd)+b'\x80\x47')
    orig=pack('<I',crc32(s))
    assert data.count(orig)==1
    data=data.replace(orig,pack('<I',crc32(s2)))
    return bytes(data),s2

def upstream():
    spec=spec_from_file_location('t33_original',HERE.parent/'t33/revision.py')
    original=module_from_spec(spec)
    spec.loader.exec_module(original)
    v,b,s,ipl,e=original.build6()
    assert v==service.T33 and b==layout.OLD
    return v,b,s,ipl,e

@lru_cache(None)
def build6():
    if not __debug__:raise RuntimeError('Verification requires Python assertions')
    v,b,s,ipl,e=upstream()
    raw=bytearray(b)
    blocks={tempo.BASE:tempo.dsp(raw,fxcmd=PROBE_CMD),PROG:dual.dsp(raw,PROG),
            PROBE:build_probe(raw),STATE:384,tempo.CTX:10112}
    for a,block in blocks.items():print('LOAD',hex(a),len(block) if isinstance(block,bytes) else 'FILL '+str(block))
    v,s2=ui_patch(tempo.mcu(v),s,ipl)
    assert raw[0x80000:0x80ffc]==s and len(s2)==4092
    raw[0x80000:0x80ffc]=s2
    pack_into('<H',raw,0x80ffe,0)
    pack_into('<H',raw,0x80ffe,(factory_word_sum(b[0x80000:0x81000])-factory_word_sum(raw[0x80000:0x81000]))&65535)
    target=layout.link(raw,blocks)
    vsb=service.patch(v,target)
    assert factory_word_sum(target[:0x80000])==factory_word_sum(b[:0x80000]) and not factory_word_sum(target)
    assert vsb[256+0x7800:256+0x7c00]==service.T33[256+0x7800:256+0x7c00]
    for a,x in blocks.items():
        x=bytes(x)
        assert extract_region(target,2,a,len(x))==x
    print('SECTORS',len(service.sectors(target)),len(service.differences(layout.OLD,target)))
    print('PAIR',sha256(vsb).hexdigest(),sha256(target).hexdigest())
    return vsb,target,s2,ipl,e
if __name__=='__main__':build6()
