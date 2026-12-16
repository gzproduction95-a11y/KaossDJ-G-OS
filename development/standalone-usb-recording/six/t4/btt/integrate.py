"""Deploy the offline BF527 tempo kernel and bounded Tap/A/B protocol into T3.3."""
from pathlib import Path
from runpy import run_path
from struct import iter_unpack, pack, pack_into
from side import asm, call, direct_jump, replace
from build import assemble, APP_ADDRESS
from check_dsp_trace_observer import load
from dsp_r9_layout import stream_offset

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[3]
REF=ROOT/'离线研究/BTT短时复核/BF527'
BASE,CTX,GATE=0xe78000,0xe7b000,0xe7f32c
CTRL=CTX+2880
SLOTS=((0xdfbc,0xdffc),(0xe130,0xe160),(0xe164,0xe192),
       (0xe196,0xe1c2),(0xe1c6,0xe1f0),(0xfaac,0xfad8))

def mcu(vsb,idle=None):
    code=assemble(HERE/'mcu.S',(() if idle is None else (f'IDLE={idle & ~1:#x}',)))
    original=next((ROOT/'固件交付/DualDeck-T3.3').glob('*.vsb')).read_bytes()
    def off(a):return a-APP_ADDRESS+256
    out=bytearray(vsb)
    prev=SLOTS[0][0]
    for a,z in SLOTS:
        assert not any(code[prev-0xdfbc:a-0xdfbc])
        assert original[off(a):off(z)]==vsb[off(a):off(z)],hex(a)
        part=code[a-0xdfbc:z-0xdfbc]
        out[off(a):off(a)+len(part)]=part
        prev=z
    assert len(code)<=prev-0xdfbc
    pack_into('<H',out,270,0)
    pack_into('<H',out,270,-sum(x for x, in iter_unpack('<H',out[256:]))&65535)
    return bytes(out)

def blob(base=BASE, observe=None, fxcmd=None):
    t=run_path(str(REF/'tables.py'))
    tables=pack('<768h',*(t['window']+[u//2 for u in t['rev']]+t['tw']))
    adapter=(HERE/'adapter.S').read_text()
    kernel=''.join((REF/(file+'.S')).read_text() for file in ('stream','flux','score'))
    def emit(table):
        init='\n'.join(load('P0',ptr)+f' [{reg}+{n}]=P0;' for reg,n,ptr in [
            ('P5',36,table+1024),('P5',40,table),('P5',44,table+512),
            ('P5',48,CTX+1600),('P5',52,CTX+2624),
            ('P4',0,CTX+0xbc0),('P4',16,CTX+0xfc0),('P4',20,CTX+0xb80),
            ('P3',0,CTX+0xfc0),('P3',8,CTX+0x1be0),('P3',12,CTX+0x15d0)])
        src=adapter.replace('@INIT@',init)
        for name,ptr,regs in [('GATE',GATE,[0,1,4]),('CTRL',CTRL,[1,4]),('CTX',CTX,[5])]:
            for r in regs:src=src.replace(f'@{name}_P{r}@',load(f'P{r}',ptr))
        return bytearray(asm(src+kernel+'\n.balign 4\n'))
    code=emit(base)
    code2=emit(base+len(code))
    assert len(code)==len(code2) and len(code)%4==0
    code=code2
    for marker,target in [(1,fxcmd),(2,0xe7f4a2),(3,observe)]:
        j=code.index(pack('<HH',0xdead,0x1400+marker))
        code[j:j+4]=direct_jump(base+j,target) if target is not None else (asm('.text\n RTS; NOP;\n') if marker==1 else bytes(4))
    assert len(code)+len(tables)<=4200
    return bytes(code)+tables

def dsp(raw,base=BASE,observe=None,fxcmd=None):
    body=blob(base,observe,fxcmd)
    ref=next((ROOT/'固件交付/DualDeck-T3.3').glob('*.bin')).read_bytes()
    i=stream_offset(ref,0xe7f49e,4)
    replace(raw,0xe7f49e,ref[i:i+4],direct_jump(0xe7f49e,base))
    replace(raw,0xe9e938,call(0xe9e938,0xe7f258),call(0xe9e938,base+0x60))
    return body

if __name__=='__main__':
    p=ROOT/'固件交付/DualDeck-T3.3'
    print('BTT target',len(dsp(bytearray(next(p.glob('*.bin')).read_bytes()))))
    print('MCU',len(mcu(next(p.glob('*.vsb')).read_bytes())))
