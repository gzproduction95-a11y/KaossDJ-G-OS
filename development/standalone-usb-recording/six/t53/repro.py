"""XY 52 held BEFORE right jog, regular guard, timed closed callback.
Repeat non-silent input for whole run; no output to speakers or unit."""
from audio52 import *
from struct import unpack_from
from math import log10,sqrt
from pathlib import Path
D=Path(__file__).resolve().parents[3]/'固件交付/DualDeck-T5.2'
def stats(data):
    x=[a for a, in iter_unpack('<i',data)]
    return tuple(round(20*log10(max(1,v)/2**31),2) for v in (max(map(abs,x)),sqrt(sum(a*a for a in x)/len(x))))+(sum(abs(a)>=0x7ffe0000 for a in x),)
def run52(c,second=42,xy=(64,64),pitch=64,frames=2048,depth=127,blocked=False):
    im,put,ctl=prepare()
    for addr in (0xe9e918,0xe9eb62,0xe9eb6e):put(addr,extract_region(c.dsp,2,addr,4))
    x,y=xy
    ctl+=select(52)+send(0xc,x)+pump()+send(0xd,y)+pump()+send(0x5c,127)+pump()+send(0x6e,depth)+pump()
    ctl+=engine.bind_factory(engine.preset(52))
    size=frames*8
    im[live.realtime.INPUT]=make_input(2*frames)[:size]
    im[live.factory.METER]=pack('<2I',0,live.TRACE)
    cycle=C.call(live.factory.RUN_CHAIN)+C.readout(((live.factory.METER,4),(MODE,4),(STATE+4,12),(STATE+36,28),(0xe79110,16)))
    ctl+=cycle
    if second:ctl+=start(2,second,64,pitch)+pump()
    ctl+=cycle
    if second:ctl+=stop(2)
    ctl+=cycle+send(0x5c,0)+pump()+cycle+C.halfwords(0x6000,C.HALT)
    stride=size*4+64
    out=bench.run(engine,im,ctl,{'run':(live.factory.RUN_CHAIN,live.realtime.runner_asm(size,''))},frames*4,4*stride)
    parts=[]
    for stage in range(4):
        r=out[stride*stage:stride*(stage+1)]
        peak,mode,native,owners,prog,flags,high,trips,last,busy,_,_,marker,_,_,_=unpack_from('<16I',r,size*4)
        assert not busy
        snd=r[size*3:size*4]
        print('stage',stage,'n',second,xy,pitch,depth,'peak/rms dBFS/nearFS',stats(snd),'cycles',peak,high,'mode',mode,'owner',hex(owners&65535),'native',hex(native),'flags',hex(flags),'guard',trips,hex(marker),flush=True)
        if stage==1 and second and not blocked:assert owners&65535==0x300 and native&4
        if stage!=1 or blocked:assert not mode and not (owners&65535)
        parts.append(snd)
    return parts
if __name__=='__main__':
    with isolated():
        _,c=candidate()
        assert next(D.glob('*.vsb')).read_bytes()==c.vsb and next(D.glob('*.bin')).read_bytes()==c.dsp
        print('published pair verified',c.hashes)
        for n in [42,0,75]:run52(c,n)
        for pair,p in [((106,116),64),((0,0),0),((127,127),127)]:run52(c,42,pair,p)
