"""Production mixer. Both release orders, re-entry, then master zero/full."""
from repro import *
from build53 import isolated,candidate
def trial(c,early,second,frames=2048):
    im,put,ctl=prepare()
    for a in (0xe9e918,0xe9eb62,0xe9eb6e):put(a,extract_region(c.dsp,2,a,4))
    down=send(0x5c,127)+pump()
    up=send(0x5c,0)+pump()
    touch=start(2,second,64,64)+pump()
    release=stop(2)+pump()
    ctl+=select(52)+send(0xc,64)+pump()+send(0xd,64)+pump()+down+send(0x6e,127)+pump()
    ctl+=engine.bind_factory(engine.preset(52))
    size=frames*8
    im[live.realtime.INPUT]=make_input(2*frames)[:size]
    im[live.factory.METER]=pack('<2I',0,live.TRACE)
    cycle=C.call(live.factory.RUN_CHAIN)+C.readout(((MODE,4),(STATE+8,4),(STATE+36,28)))
    seq=[(b'',0),(touch,2)]
    if early:seq.extend([(up,3),(down,2),(up,3),(release,0)])
    else:seq.extend([(release,0),(touch,2),(release,0),(up,0)])
    seq.extend([(send(0x16,0)+pump(),0),(send(0x16,127)+pump(),0)])
    for command,mode in seq:ctl+=command+cycle
    ctl+=C.halfwords(0x6000,C.HALT)
    stride=size*4+36
    out=bench.run(engine,im,ctl,{'run':(live.factory.RUN_CHAIN,live.realtime.runner_asm(size,''))},frames*len(seq),len(seq)*stride)
    peaks=[]
    for i,(_,want) in enumerate(seq):
        row=out[i*stride:][:stride]
        mode,owners,flags,peak,trips,last,busy,_,_=unpack_from('<9I',row,4*size)
        audio=row[3*size:4*size]
        pk,rms,near=stats(audio)
        print(second,early,i,'mode',mode,'peak',pk,rms,near,'cycles',peak,'trips',trips,flush=True)
        assert mode==want and not busy and not trips and not near
        if i>=5:assert not (owners&65535)
        if i==6:assert not any(audio[-4096:])
        else:assert any(audio[-4096:])
        peaks.append(pk)
    print('max step',max(peaks[i]-peaks[i-1] for i in range(1,6)))
    assert max(peaks[1:6])<=peaks[0]+3
with isolated():
    _,c=candidate()
    print(c.hashes)
    for early in (True,False):trial(c,early,42)
    print('PASS dual XY52 right42 re-entry, release both ways, Master zero/full')
