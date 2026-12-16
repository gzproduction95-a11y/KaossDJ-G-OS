"""Exercise a gesture, release, then native B6 16 00/7F with no reboot."""
from audio import *
import audio
def volume(c,source,n):
    frames=2048
    image,put,ctl=prepare()
    for address in (0xe9e918,0xe9eb62,0xe9eb6e):put(address,extract_region(c.dsp,2,address,4))
    pcm=make_input(frames);size=len(pcm)
    image[live.realtime.INPUT]=pcm
    image[live.factory.METER]=pack('<2I',0,live.TRACE)
    cycle=C.call(live.factory.RUN_CHAIN)+C.readout(((0xff803c0c,4),(0xff803bec,4),(MODE,4),(STATE+8,4)))
    ctl+=start(source,n,106,116)+pump()+engine.bind_factory(engine.preset(n))+cycle
    ctl+=stop(source)+engine.bind_factory(engine.preset(1))+cycle+send(0x16,0)+pump()+cycle+send(0x16,127)+pump()+cycle
    ctl+=C.halfwords(0x6000,C.HALT)
    program={'run':(live.factory.RUN_CHAIN,live.realtime.runner_asm(size,''))}
    stride=4*size+16
    out=bench.run(engine,image,ctl,program,frames*4,stride*4)
    levels=[]
    for step in range(4):
        row=out[step*stride:step*stride+stride]
        w=unpack_from('<4I',row,4*size)
        tail=max(abs(a) for a, in iter_unpack('<i',row[4*size-size//4:4*size]))
        levels.append(tail)
        assert w[2]==0 and w[3]&65535==(source+1 if step==0 else 0)
        print('source',source,'fx',n,'step',step,'last 512 peak',tail,'state',w,flush=True)
    assert all(levels[i]>0 for i in [0,1,3]) and levels[2]==0
from build54 import candidate,isolated
if __name__=='__main__':
    with isolated():
        audio.b,audio.c=candidate(); c=audio.c
        print('Volume',c.hashes)
        for source,n in enumerate([52,75,1,34,14,42,63,48],1):volume(c,source,n)
        print('PASS two wheels and six assigned keys: release, mute, reopen with audio running')
