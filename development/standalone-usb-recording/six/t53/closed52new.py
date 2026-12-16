"""Repeat modeled inputs with installed callbacks (including cycle guard).
Use full virtual mixer and no dispatch trace. Monitor sent samples directly."""
from audio52 import *
from struct import unpack_from
def exercise(c,n,m,frames=512):
    image,put,ctl=prepare()
    # Include the installed stream-session pointer (factory used the slot for other data).
    for address in (0xe9e918,0xe9eb62,0xe9eb6e):
        put(address,extract_region(c.dsp,2,address,4))
    ctl+=start(1,n,106,116)+pump()+engine.bind_factory(engine.preset(n))
    if m: ctl+=start(2,m,95,32)+pump()
    pcm=make_input(frames);size=len(pcm)
    image[live.realtime.INPUT]=pcm
    image[live.factory.METER]=pack('<2I',0,live.TRACE)
    ctl+=C.call(live.factory.RUN_CHAIN)
    ctl+=C.readout(((live.factory.METER,4),(MODE,4),(STATE+36,28),(0xe79110,16)))
    ctl+=stop(1)+pump()
    if m:ctl+=stop(2)+pump()
    ctl+=meta()+C.halfwords(0x6000,C.HALT)
    program={'run':(live.factory.RUN_CHAIN,live.realtime.runner_asm(size,''))}
    out=bench.run(engine,image,ctl,program,frames,4*size+72)
    state=unpack_from('<18I',out,4*size)
    peak,active,_,high,trips,last,busy=state[:7]
    signal=sum(1 for a, in iter_unpack('<i',out[3*size:4*size]) if a)
    print(n,m,'frames',frames,'nonzero',signal,'peak',peak,'active',active,'high',high,'trips',trips,'last',last,'end',state[13:15],flush=True)
    assert signal>0 and not busy and state[13]==0 and state[14]&65535==0
    if m:
        assert state[9:13]==(0x52320302,high,trips,last) and high>=last>0
        assert (active==2 and not trips) or (not active and trips==1)
    else:
        assert not (active or high or trips or last)
    return trips,out[3*size:4*size]
from build53 import candidate,isolated
if __name__=='__main__':
    with isolated():
        _,c=candidate()
        print('Integrated',c.hashes)
        for n,m in [(52,0),(34,0),(52,75),(1,34),(79,33),(33,79)]:
            frames=32768 if 79 in (n,m) else 512
            trips,data=exercise(c,n,m,frames)
            if 79 not in (n,m):assert not trips
            else:
                assert trips==1
                _,ref=exercise(c,n,0,frames)
                assert data[-frames*4:]==ref[-frames*4:] and any(ref[-frames*4:])
                print('PASS post-trip last 16384 frames match primary alone',n,flush=True)
        print('PASS production callback, running audio, guard and owner release')
