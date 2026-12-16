import audio
from audio import *
from repro import stats
def wave(n,m,frames=2048):
    im,put,ctl=prepare()
    for addr in (0xe9e918,0xe9eb62,0xe9eb6e):put(addr,extract_region(audio.c.dsp,2,addr,4))
    ctl+=select(n)+send(0xc,86)+pump()+send(0xd,66)+pump()+send(0x5c,127)+pump()+send(0x6e,127)+pump()
    ctl+=engine.bind_factory(engine.preset(n))
    size=frames*8
    im[live.realtime.INPUT]=make_input(2*frames)[:size]
    im[live.factory.METER]=pack('<2I',0,live.TRACE)
    cycle=C.call(live.factory.RUN_CHAIN)+C.readout(((live.factory.METER,4),(STATE,40)))
    ctl+=cycle
    if m:ctl+=start(2,m,64,64)+pump()+engine.bind_factory(engine.preset(m))
    ctl+=cycle
    if m:ctl+=stop(2)+engine.bind_factory(engine.preset(n))
    ctl+=cycle+send(0x5c,0)+pump()+cycle+C.halfwords(0x6000,C.HALT)
    stride=size*4+44
    out=bench.run(engine,im,ctl,{'run':(live.factory.RUN_CHAIN,live.realtime.runner_asm(size,''))},frames*4,4*stride)
    parts=[]
    for stage in range(4):
        r=out[stride*stage:stride*(stage+1)]
        peak,rx,native,owners,prog,_,_,loads,msg,desired,unused=unpack_from('<11I',r,size*4)
        snd=r[size*3:size*4]
        print(n,m,stage,'peak/rms dBFS/nearFS',stats(snd),'cycles',peak,'owner',owners&255,'native',hex(native),'loads',loads,flush=True)
        assert (owners&255)==(3 if stage==1 and m else 0)
        assert bool(native&4)==(stage!=3)
        assert not stats(snd)[2] and 0<peak<43008
        parts.append(snd)
    return parts
with isolated():
    audio.b,audio.c=candidate()
    print(audio.c.hashes)
    for n in [52,1]:
        control=wave(n,0)
        r=wave(n,42)
        assert control[0]==r[0] and control[1]!=r[1] and any(r[1])
        print('PASS waveform change',n,42)
