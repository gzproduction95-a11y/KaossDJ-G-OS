"""Use an extra RAM-only simulator input at the Cue sum. No device image is produced."""
from envlab import SIM,ASM,OBJCOPY
from headphone import (A,B,SILENCE,OBJECT,constant,call,halfwords,readout,HALT,
                        initialize,make_elf,ENTRY,run_elf,SIM_OPTIONS,extract_region,stock,raw,put)
from check_dsp_trace_observer import assemble
from dsp_duplex_layout import direct_jump
from tempfile import TemporaryDirectory
from pathlib import Path
from functools import lru_cache
from struct import pack,unpack

TAP=0xffa04fe2
ADAPTER=0xffa0c000
BUF=0x28600
CURSOR=0x28500
TAG=(0x100000,-0x110000,0x200000,0,-0x50000,0x30000,0,0x210000)

@lru_cache(None)
def adapter():
    # Add stereo test input to R4/R5 after the two Cue gates, before Balance
    # and volume. Replay the displaced instruction bundle in simulator scratch.
    with TemporaryDirectory() as d:
        body=assemble('''.text
[--SP] = P0;
[--SP] = P1;
[--SP] = R0;
P0.L=0x8500;
P0.H=2;
P1=[P0];
R0=[P1++];
R4=R4+R0 (S);
R0=[P1++];
R5=R5+R0 (S);
[P0]=P1;
R0=[SP++];
P1=[SP++];
P0=[SP++];
''',ASM,OBJCOPY,Path(d))
    orig=stock[0xffa00000][TAP-0xffa00000:TAP+8-0xffa00000]
    assert orig.hex()=='10c814861b90049c'
    body+=orig
    return body+direct_jump(ADAPTER+len(body),TAP+8)

@lru_cache(None)
def mix(a=A,b=B,hp=TAG,cues=0,balance=0,volume=127,master=127,fx=False,adapter_on=True):
    low,prog,regions=initialize(stock,a,b,3,master,False,0x10000000 if fx else None)
    for addr,size in ((0xe7f480,176),(0xe7f300,372)):
        regions[addr]=extract_region(raw,2,addr,size)
    # The one-block mixer fixture starts downstream of the ADC and Cue writers.
    # Seed their separate stereo buffers independently of the new monitor signal.
    regions[0xff900000][:64]=pack('<16i',*(a+b))
    if adapter_on:
        regions[0xffa00000][0x4fe2:0x4fe6]=direct_jump(TAP,ADAPTER)
        regions[ADAPTER]=adapter()
    prog+=put(CURSOR,BUF)
    low[BUF-ENTRY:BUF-ENTRY+32]=pack('<8i',*hp)
    for addr,v in [(0xe9e008,volume),(0xe9e022,balance),(0xe9e076,127 if cues&1 else 0),(0xe9e050,127 if cues&2 else 0)]:
        prog+=call(addr,v)
    for i in range(5):
        prog+=constant(9,0xff803cf4+i*4)+halfwords(0x9108)
        prog+=constant(9,0xff803c98+i*4)+halfwords(0x9308)
    prog+=call(0xe9e3fc,OBJECT)+call(0xe9e63e,OBJECT)
    fields=((0xff900040,64),(0xff8000c0,64),(0xff800240,64),(CURSOR,4))
    prog+=readout(fields)+halfwords(0x6000,HALT)
    low[:len(prog)]=prog
    elf=make_elf([('.harness',ENTRY,low)]+[(f'.dsp_{k:x}',k,v) for k,v in regions.items()])
    v=unpack('<49i',run_elf(SIM,SIM_OPTIONS,elf,196))
    assert v[-1]==BUF+32*adapter_on
    assert v[8:16]==v[17:32:2]
    return v[:8],v[8:16],v[17:32:2],v[33:48:2]

def check():
    for fx in (False,True):
        for cues in range(4):
            def render(**kw):return mix(cues=cues,fx=fx,**kw)
            stock_ref=render(hp=SILENCE,adapter_on=False)
            assert render(hp=SILENCE)==stock_ref
            sig=render()
            assert sig[:3]==stock_ref[:3] and sig[3]!=stock_ref[3]
            assert bool(any(stock_ref[3]))==bool(cues)
            blocked=render(volume=0)
            assert not any(blocked[3]) and sig[:3]==blocked[:3]
            muted=render(master=0)
            assert sig[3]==muted[3] and not any(muted[1]) and sig[0]==muted[0]
            assert render(balance=127)==render(balance=127,hp=SILENCE)
            assert render(balance=64)[3]!=render(balance=64,hp=SILENCE)[3]
            assert 0<max(map(abs,render(volume=32)[3]))<max(map(abs,sig[3]))
            for i in range(2):
                variant=render(**({'a':SILENCE} if not i else {'b':SILENCE}))
                assert (variant[3]!=sig[3])==bool(cues&(1<<i)),(fx,cues,i,variant[3],sig[3])
                assert variant[0]!=sig[0]
    for side in (0,1):
        h=tuple(t if n%2==side else 0 for n,t in enumerate(TAG))
        isolated=mix(a=SILENCE,b=SILENCE,hp=h)
        assert not any(isolated[0]+isolated[1]) and any(isolated[3][side::2])
        assert not any(isolated[3][1-side::2])
    assert mix(fx=True)[0]!=mix(fx=False)[0]
    print('PASS Blackfin monitor/Cue/Balance/volume/Master/Tremolo L/R',mix.cache_info().misses,'renders')
if __name__=='__main__':check()
