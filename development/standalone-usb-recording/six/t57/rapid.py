import audio
from audio import *
from repro import stats
from history import RING,HEAD,COUNT,PROGRAMS
def rapid(c):
    im,put,ctl=prepare()
    for addr in (0xe9e918,0xe9eb62,0xe9eb6e):put(addr,extract_region(c.dsp,2,addr,4))
    ctl+=select(52)+send(0xc,64)+pump()+send(0xd,64)+pump()+send(0x5c,127)+pump()+send(0x6e,127)+pump()
    ctl+=engine.bind_factory(engine.preset(52))
    frames=128;size=frames*8
    im[live.realtime.INPUT]=make_input(2*frames)[:size]
    im[live.factory.METER]=pack('<2I',0,live.TRACE)
    cycle=C.call(live.factory.RUN_CHAIN)+C.readout(((live.factory.METER,4),(STATE,40)))
    expected=[]
    for j in range(50):
        k=1+j%10
        if k>=9:k=0
        n=[52,42,1,34,14,63,48,75][j%8]
        ctl+=start(k,n)+pump()+engine.bind_factory(engine.preset(n))+cycle
        expected.append((k+1,n))
    ctl+=stop(k)+engine.bind_factory(engine.preset(52))+cycle+send(0x5c,0)+pump()+cycle+C.halfwords(0x6000,C.HALT)
    expected.extend([(0,1),(0,1)])
    stride=size*4+44
    out=bench.run(engine,im,ctl,{'run':(live.factory.RUN_CHAIN,live.realtime.runner_asm(size,''))},frames*52,52*stride)
    for i,expect in enumerate(expected):
        r=out[stride*i:stride*(i+1)]
        peak,rx,native,owners,prog,_,_,loads,msg,desired,unused=unpack_from('<11I',r,size*4)
        snd=r[size*3:size*4]
        assert (owners&255,1+(msg>>24))==expect and msg==desired
        assert bool(native&4)==(i!=51)
        print(i,expect,stats(snd),peak)
        assert not stats(snd)[2] and 0<peak<43008
    print('PASS 50 consecutive selections with audio blocks and release')
def retro(n):
    im,put,ctl=prepare()
    ramp=b''.join(pack('<hh',2000+(i%11000),-16000+(i%6000)) for i in range(65536))
    im[RING]=ramp
    im[HEAD]=pack('<II',18924,COUNT)
    ctl+=start(1,n,106,116)+pump()+engine.bind_factory(engine.preset(n))
    first=d.HISTORY if n==66 else d.HISTORY+BANK+384000-4
    ctl+=C.readout(((first,4),(first+384000,4)))+C.halfwords(0x6000,C.HALT)
    endpoints=unpack_from('<4h',execute(im,ctl,140000000))
    L,R=unpack_from('<2h',ramp,18923*4)
    assert (endpoints[0],endpoints[2])==(R,L) if n==66 else (endpoints[1],endpoints[3])==(L,R),endpoints
    print('PASS rolling memory',n,endpoints)
with isolated():
    audio.b,audio.c=candidate()
    print(audio.c.hashes)
    rapid(audio.c)
    for n in PROGRAMS:retro(n)
