"""Exercise the packaged 2.0.2 and 2.0.3 dispatchers with a burst and true input silence.
The reference executes native zero-pressure release with the same graph and
coordinates. Real shortcut cases contain only the actual wire stop message."""
from build60 import base,isr,BIN59,V59
from dataclasses import replace
from types import SimpleNamespace
from sys import argv
import audio,waits
from audio import C,engine,prepare,select,send,pump,start,stop,live,make_input,bench,STATE
from struct import unpack_from,iter_unpack
from math import log10
from hashlib import sha256
from pathlib import Path
from time import time
def render(n,path,source=2,x=64,y=64):
    first=n if path in ('center',) else 1
    im,put,code=prepare()
    jump,im[waits.HANDLER]=waits.fixture(12)
    put(waits.WAIT,jump); im[waits.LOG]=bytes(16)
    def bind(f):return engine.bind_factory(engine.preset(f))
    def cc(k,v):return send(k,v)+pump()
    code+=select(first)+pump()+bind(first)+waits.play(128)+cc(12,x)+cc(13,y)+cc(0x6e,127)
    code+=cc(0x5c,127) if path=='center' else start(source,n,x,y)+pump()+bind(n)
    frames=4096
    silence=4*frames
    im[live.realtime.INPUT]=make_input(frames*2)[:frames*8]+bytes(silence*8)
    def renderpart(i):
        return C.constant(1,live.TRACE)+C.constant(2,frames)+C.call(live.factory.RUN,live.realtime.INPUT+(frames*8 if i else 0))+C.call(live.factory.RUN_CHAIN)
    code+=renderpart(0)
    if path=='center':code+=cc(0x5c,0)
    elif path=='letgo':code+=C.constant(0,x*516)+C.constant(1,y*516)+C.constant(2,0)+C.call(0xade58e)
    else:code+=stop(source)
    if path=='old':code+=bind(first)
    code+=C.readout(((STATE,40),))+renderpart(1)*4+C.halfwords(0x6000,C.HALT)
    routine=live.factory.batch_asm().replace(live.factory.load('P1',isr.MIX),live.factory.load('P1',isr.BASE))
    assert routine!=live.factory.batch_asm()
    dump=f""".text
{isr.load('P0',live.TRACE)}
{isr.load('P1',frames*8)}
LSETUP(rd,wr) LC0=P1;
rd: R0=B[P0++] (Z);
wr: OUTC R0;
RTS;
"""
    out=bench.run(engine,im,code,{'run':(live.factory.RUN,routine),'dump':(live.factory.RUN_CHAIN,dump)},frames+silence,(frames+silence)*8+40)
    fields=out[frames*8:frames*8+40]
    before=out[:frames*8]
    after=out[frames*8+40:]
    loads=unpack_from('<I',fields,24)[0]
    if path=='new':
        assert loads==1 and fields[37]==1 and not fields[8] and not fields[14] and not fields[15],fields.hex()
    if path=='old':assert loads==2 and not fields[8] and fields[37]==0
    def pk(x):return round(20*log10(max(1,max(abs(i) for i, in iter_unpack('<i',x)))/2**31),1)
    # Exclude the first block from the energy comparison to avoid counting
    # immediate leakage as repeats. Match the actual reference on ALL frames.
    level=pk(after[frames*8:])
    print(n,path,source,'@',x,y,'loads',loads,'peak dBFS after 85 ms',level,'wave',sha256(after).hexdigest()[:12],flush=True)
    return before,after,level

def old_image(b,c):
    blocks=dict(b.blocks)
    offset=c.dsp.index(blocks[base.controller.BASE])
    size=int.from_bytes(BIN59[offset-8:offset-4],'little')
    blocks[base.controller.BASE]=base.extract_region(BIN59,2,base.controller.BASE,size)
    return SimpleNamespace(blocks=blocks,patches=b.patches), replace(c,vsb=V59,dsp=BIN59)
if __name__=='__main__':
    with base.isolated():
        b,c=base.candidate()
        print('target',c.hashes)
        waits.L=waits.R=0
        for i,n in enumerate([int(a) for a in argv[1:]] or [58,46,52,54]):
            src=[2,3,1,0][i%4]
            audio.b,audio.c=old_image(b,c)
            old=render(n,'old',src)
            audio.b,audio.c=b,c
            center=render(n,'center',src)
            ref=render(n,'letgo',src)
            actual=render(n,'new',src)
            assert actual[:2]==ref[:2] and actual[0]==old[0],n
            assert actual[2]>-60 and center[2]>-60 and actual[2]>old[2]+15, (n,old[2],actual[2])
            print('PASS',n,'nonzero repeats after release and exact match to native release from the same shortcut state')
        print('PASS release comparison complete')
