"""A low-pass should attenuate a 6 kHz note on the FIRST touch after echo.
Compare actual audio late in touch 1 and touch 2, with and without movement.
This catches false release even if the program number and touch bit look right.
"""
import audio, waits
from first import cc, bind, fields, state, W, base, C, engine, prepare, select, send, pump, start, stop, live, bench, isr
from struct import pack, iter_unpack
from math import log10
from sys import argv
from hashlib import sha256
from render_dub_echo import absolute_write
from build61 import V60, BIN60
from types import SimpleNamespace
from dataclasses import replace

def released203(b,c):
    blocks=dict(b.blocks)
    pc=base.controller.BASE
    offset=c.dsp.index(blocks[pc])
    size=int.from_bytes(BIN60[offset-8:offset-4],'little')
    blocks[pc]=base.extract_region(BIN60,2,pc,size)
    return SimpleNamespace(blocks=blocks,patches=b.patches),replace(c,vsb=V60,dsp=BIN60)

def native_motion(x,y):
    # Factory event #1, consumed by FFA0B066. Specify the physical X/Y
    # and gate explicitly so this oracle does not use the UART cache.
    return (absolute_write(0xe94134,1)+absolute_write(0xe94148,x+(y<<8)+(127<<16))+pump())


def energy(buf):
    return sum(x*x for x, in iter_unpack('<i',buf))/max(1,len(buf)//4)
def dB(a,b):
    return round(10*log10(max(1,energy(a))/max(1,energy(b))),2)
def trial(src,tail,*,after='xy',n=1,firstx=12,y=36,debug=True,frames=2048,reference=False,oracle=False):
    im,put,code=prepare()
    jump,im[waits.HANDLER]=waits.fixture(12)
    put(waits.WAIT,jump); im[waits.LOG]=bytes(16)
    code+=select(n)+pump()+bind(n)+waits.play(128)+cc(0x6e,127)
    pcm=b''.join(pack('<ii',v,v) for v in (0,111218280,157286400,111218280,0,-111218280,-157286400,-111218280))*(frames//8)
    im[live.realtime.INPUT]=pcm
    read=C.readout(fields)
    block=C.constant(1,live.TRACE)+C.constant(2,frames)+C.call(live.factory.RUN,live.realtime.INPUT)+C.call(live.factory.RUN_CHAIN)+read
    code+=block
    if not reference:
        code+=start(src,tail,64,64)+pump()+bind(tail)+block+stop(src)+waits.play(128)
    else:
        code+=block+waits.play(128)
    def touch():
        cmd=cc(12,firstx)+cc(13,y)+cc(0x5c,127)
        if after=='gate':cmd=cc(0x5c,127)
        return cmd
    for i in range(2):
        code+=touch()+(bind(n) if not i and n!=tail and not reference else b'')+waits.play(100)
        x0,y0=(0,0) if after=='gate' and i==0 else (firstx,y)
        if after in ('xy','gate','x'):
            x0=firstx+1
            code+=native_motion(x0,y0) if oracle and not i else cc(12,x0)
        if after in ('xy','gate','y'):
            y0=y+1
            code+=native_motion(x0,y0) if oracle and not i else cc(13,y0)
        code+=block+cc(0x5c,0)+block
    code+=C.halfwords(0x6000,C.HALT)
    routine=live.factory.batch_asm().replace(live.factory.load('P1',isr.MIX),live.factory.load('P1',isr.BASE))
    dump=f""".text
{isr.load('P0',live.TRACE)}
{isr.load('P1',frames*8)}
LSETUP(rd,wr) LC0=P1;
rd: R0=B[P0++] (Z);
wr: OUTC R0;
RTS;
"""
    size=len(pcm)+W
    out=bench.run(engine,im,code,{'run':(live.factory.RUN,routine),'dump':(live.factory.RUN_CHAIN,dump)},frames*6,size*6)
    blocks=[out[i:i+size] for i in range(0,len(out),size)]
    snd=[b[len(pcm)//2:-W] for b in blocks]
    assert energy(snd[0])>0
    levels=[dB(x,snd[0]) for x in snd]
    label=f'src={src} fx={tail} -> pad {n}, {after}'
    print(label,'dB vs measured dry output (dry / shortcut / first / up / second / up)',levels,flush=True)
    if debug:
        for i in (2,4):print('envelope', i//2, [dB(blocks[i][j:j+2048],snd[0]) for j in range(0,len(pcm),2048)])
        for i in (2,4):print('contact',i//2,state(blocks[i][-W:]),'wave',sha256(snd[i]).hexdigest()[:12])
    return [b[:-W] for b in blocks],levels

def verify():
    b,c=base.candidate()
    previous=released203(b,c)
    print('target',c.hashes)
    print('baseline',previous[1].hashes[:2])
    # First and second gestures see different filter histories. Even on
    # untouched stock, residual transients make their total RMS differ.
    # Compare every sample against an independent, same-history fixture.
    for src,fx,seq in ((1,52,'xy'),(2,46,'gate'),(0,58,'x'),(5,54,'y'),(1,52,'still')):
        audio.b,audio.c=previous
        if seq=='xy':
            _,old=trial(src,fx,after=seq,debug=False)
            assert abs(old[2])<0.1 and old[4]<-15,('2.0.3 regression not reproduced',old)
        ref,_=trial(src,fx,after=seq,oracle=True,debug=False)
        audio.b,audio.c=b,c
        actual,levels=trial(src,fx,after=seq,debug=False)
        assert abs(levels[3])<0.1 and abs(levels[5])<0.1,levels
        assert -80<levels[2]<-15 and -80<levels[4]<-15,('both touches must filter sound',levels)
        assert actual[:3]==ref[:3],('first gesture differs from native event',src,fx,seq)
        print('PASS entire first block vs reference',seq,sha256(actual[2]).hexdigest()[:16])
    print('PASS first touch after echo, both axes, single axis, gate first, still')

if __name__=='__main__':
    with base.isolated():verify()
