"""Repeat 50 changes on the linked audio path while servicing original loader polls."""
import audio
from audio import (C, engine, prepare, select, send, pump, start, stop, live, make_input,
                   bench, STATE, extract_region)
from build59 import base, isr
from waits import fixture, HANDLER, WAIT, LOG, asm
from repro import stats
from struct import pack, unpack_from
from hashlib import sha256

def sequence(c):
    im,put,ctl=prepare()
    jump,im[HANDLER]=fixture(12)
    put(WAIT,jump)
    im[LOG]=bytes(16)
    reset=asm('.text\n'+isr.load('P1',LOG)+'\nR0=0; [P1]=R0;\n')
    for addr in (0xe9e918,0xe9eb62,0xe9eb6e):
        put(addr,extract_region(c.dsp,2,addr,4))
    ctl+=select(52)+send(0xc,64)+pump()+send(0xd,64)+pump()+send(0x5c,127)+pump()+send(0x6e,127)+pump()
    ctl+=engine.bind_factory(engine.preset(52))
    frames=128
    size=frames*8
    im[live.realtime.INPUT]=make_input(2*frames)[:size]
    im[live.factory.METER]=pack('<2I',0,live.TRACE)
    cycle=C.call(live.factory.RUN_CHAIN)+C.readout(((live.factory.METER,4),(STATE,40),(LOG,16)))+reset
    ctl+=cycle
    expected=[(0,1)]
    for j in range(50):
        k=(2,1,3,4,5,6,7,8,0)[j%9]
        n=(42,52,1,34,14,63,48,75)[j%8]
        ctl+=start(k,n)+pump()+engine.bind_factory(engine.preset(n))+cycle
        expected.append((k+1,n))
    ctl+=stop(k)+engine.bind_factory(engine.preset(52))+cycle+send(0x5c,0)+pump()+cycle+C.halfwords(0x6000,C.HALT)
    expected.extend([(0,1),(0,1)])
    stride=size*4+60
    out=bench.run(engine,im,ctl,{'run':(live.factory.RUN_CHAIN,live.realtime.runner_asm(size,''))},
                  frames*len(expected),len(expected)*stride)
    total=peak=0
    digests=set()
    for i,expect in enumerate(expected):
        r=out[stride*i:stride*(i+1)]
        timing,rx,native,owners,prog,_,_,loads,msg,desired,ramp,waits,pc,mask,wrong=unpack_from('<15I',r,size*4)
        snd=r[size*3:size*4]
        assert (owners&255,1+(msg>>24))==expect and msg==desired and (prog>>16)==0
        assert bool(native&4)==(i!=52) and (ramp&65535)==0 and not wrong,(i,ramp,wrong)
        assert not stats(snd)[2] and 0<timing<43008 and any(snd),(i,timing,stats(snd))
        if 1<=i<=50:assert waits>0 and loads==i,(i,waits,loads)
        digests.add(sha256(snd).digest())
        total+=waits
        peak=max(peak,timing)
        print(i,expect,stats(snd),'polls',waits,'peak',timing)
    assert len(digests)>8
    print('PASS 50 switches, native hold/release, nonzero audio, polls serviced',total,'simulated peak',peak)
with base.isolated():
    audio.b,audio.c=base.candidate()
    print(audio.c.hashes)
    sequence(audio.c)
