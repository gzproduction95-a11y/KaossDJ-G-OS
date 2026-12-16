"""Production mixer. Both release orders, re-entry, then master zero/full."""
from repro import *
from t5.panel.dsp.check_controller import xy as move
from build53 import isolated,candidate
def trial(c,enabled,second,frames=2048):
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
    seq=[(b'',0)]
    for i in range(24):
        seq.extend([(start(2,second,64,(i*41)%128)+pump(),2),
                    (move(2,(i*17)%128,(i*41+11)%128)+pump(),2),
                    (release,0)])
    seq.extend([(up,0),(send(0x16,0)+pump(),0),(b"",0),(b"",0),(b"",0),(send(0x16,127)+pump(),0)])
    if not enabled:seq[1:73]=[(b'',0)]*72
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
        print(second,enabled,i,'mode',mode,'peak',pk,rms,near,'cycles',peak,'trips',trips,flush=True)
        assert mode==want and not busy and not trips and not near
        if not mode:assert not (owners&65535)
        if i==len(seq)-2:assert not any(audio[-512:])
        elif i==len(seq)-1:assert any(audio[-512:])
        peaks.append(pk)
    return peaks
with isolated():
    _,c=candidate()
    print(c.hashes)
    dry,wet=[trial(c,e,42,512) for e in [False,True]]
    assert dry[::3]==wet[::3]
    delta=[round(w-d,2) for w,d in zip(wet,dry)]
    print('matched peak delta',delta,max(delta))
    assert max(delta)<=3
    print('PASS 24 cycles of engage, move and release with XY52 held, Master mute and restore')
