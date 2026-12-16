"""Reproduce the report while a measured 52 echo is still audible. Compare a
single press with the same native motion events. No second touch anywhere."""
import audio, waits
from first import base,C,engine,prepare,select,start,pump,stop,cc,bind,live,bench,isr,fields,state,W
from sound import dB,energy,released203,native_motion
from struct import pack
from hashlib import sha256
from sys import argv

def capture(source=1, repeats=3, reference=False):
    im,put,code=prepare()
    jump,im[waits.HANDLER]=waits.fixture(12)
    put(waits.WAIT,jump); im[waits.LOG]=bytes(16)
    code+=select(1)+pump()+bind(1)+waits.play(128)+cc(0x6e,127)
    frames=2048
    size=frames*8
    pcm=b''.join(pack('<ii',v,v) for v in (0,111218280,157286400,111218280,0,-111218280,-157286400,-111218280))*(frames//8)
    burst=audio.make_input(frames*4)[:size*2]
    im[live.realtime.INPUT]=pcm+burst+bytes(size)
    def play(index):
        return C.constant(1,live.TRACE)+C.constant(2,frames)+C.call(live.factory.RUN,live.realtime.INPUT+index*size)+C.call(live.factory.RUN_CHAIN)
    code+=play(0)+start(source,52,64,64)+pump()+bind(52)+play(1)+play(2)
    code+=stop(source)+play(3)*repeats+C.readout(fields)
    code+=cc(12,12)+cc(13,36)+cc(0x5c,127)+bind(1)+waits.play(100)
    if reference:
        code+=native_motion(13,36)+native_motion(13,37)
    else:
        code+=cc(12,13)+cc(13,37)
    code+=play(0)+C.readout(fields)+cc(0x5c,0)+play(0)+C.readout(fields)
    routine=live.factory.batch_asm().replace(live.factory.load('P1',isr.MIX),live.factory.load('P1',isr.BASE))
    dump=f""".text
{isr.load('P0',live.TRACE)}
{isr.load('P1',size)}
LSETUP(rd,wr) LC0=P1;
rd: R0=B[P0++] (Z);
wr: OUTC R0;
RTS;
"""
    count=5+repeats
    out=bench.run(engine,im,code+C.halfwords(0x6000,C.HALT),{'run':(live.factory.RUN,routine),'dump':(live.factory.RUN_CHAIN,dump)},frames*count,size*count+3*W)
    dry=out[size//2:size]
    p=size*(3+repeats)
    tail=out[size*3:p]
    q=p+W
    first=out[q:q+size]
    up=out[q+size+W:-W]
    assert out[p+37]==1 and out[-W+46:-W+48]==bytes(2)
    level=dB(first[size//2:],dry)
    recovered=dB(up[size//2:],dry)
    ring=[dB(tail[i:i+size],dry) for i in range(0,len(tail),size)]
    print('source',source,'tail levels vs dry in 42.7ms blocks',ring,'last 5.3 ms',dB(tail[-2048:],dry),'first dB',level,'up dB',recovered,'first audio',sha256(first).hexdigest()[:16],flush=True)
    return tail,first,level,recovered,dB(tail[-2048:],dry)

with base.isolated():
    b,c=base.candidate()
    print('target',c.hashes)
    old=released203(b,c)
    if len(argv)>1:
        audio.b,audio.c=old
        capture(repeats=int(argv[1]))
    else:
        audio.b,audio.c=old
        baseline=capture()
        assert abs(baseline[2])<0.1 and baseline[4]>-45
        reference=capture(reference=True)
        for src in (1,2,3):
            audio.b,audio.c=b,c
            new=capture(src)
            assert new[0]==baseline[0] and new[4]>-45
            assert new[1]==reference[1] and -80<new[2]<-15 and abs(new[3])<0.1
            assert new[1]!=baseline[1]
        print('PASS ringing echo to first native pad contact on both wheels and key, no second press')
