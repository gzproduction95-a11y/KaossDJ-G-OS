import audio
from audio import *
def render(n):
    im,put,ctl=prepare()
    for site in isr.ROUTES:put(site,isr.route_patch(live.DISPATCH_PROBE))
    frames=4096
    ctl+=start(1+n%8,n,106,116)+pump()+engine.bind_factory(engine.preset(n))
    pcm=make_input(frames);size=len(pcm)
    im[live.realtime.INPUT]=pcm
    im[live.factory.METER]=pack('<2I',0,live.TRACE)
    ctl+=C.call(live.factory.RUN_CHAIN)+C.readout(((live.factory.METER,8),))+C.halfwords(0x6000,C.HALT)
    program={'run':(live.factory.RUN_CHAIN,live.realtime.runner_asm(size,'')),
             'tap':(live.DISPATCH_PROBE,live.trace_dispatch(isr.BASE))}
    out=bench.run(engine,im,ctl,program,frames,4*size+8)
    peak,end=unpack_from('<II',out,4*size)
    assert end==live.TRACE+size*2
    ref=b''.join(out[offset:offset+8] for offset in range(0,size*2,16))
    final=b''.join(out[offset+8:offset+16] for offset in range(0,size*2,16))
    native=bench.independent(engine,(n,(106,116),127),ref,48000)
    assert final==native,(n,sha256(final).hexdigest(),sha256(native).hexdigest())
    print('match',n,peak,any(final))
    return bool(any(final))
with isolated():
 audio.b,audio.c=candidate()
 print(audio.c.hashes)
 with ThreadPoolExecutor(2) as pool:
    rows=list(pool.map(render,[24,63,66,77,79,80,81,83,84]))
 print('PASS 9 extended PCM matches; nonzero',sum(rows))
