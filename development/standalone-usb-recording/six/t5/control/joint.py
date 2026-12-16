"""Route T5 panel messages through DSP queue and compare with stock serial rendering."""
from verify import *
import sys,struct
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'engine'))
import live_audio as live
import native_dual as bench
bench.setup_native(engine)
import dma_timing
from t5.panel.dsp.check_controller import start,pump
from verify_fx import model

def joint(n,m,route,frames,timing=False):
    assert n!=m and 1<=n<=86 and 1<=m<=86
    b,c=target()
    rate=48000
    image,put,ctl=bench.setup_standalone(engine,rate)
    staged=fixture(True,rate)
    for a in [*b.blocks,*(a for a,z in BASE_RANGES if 0xe78000<=a<0xe80000)]:
        image[a]=bytearray(staged[a])
    for addr,data in b.patches.items():put(addr,data)
    model(put)
    for addr in (0xffa0ae46,0xffa07eac,0xffa0806a,0xffa07d70,0xffa0aee4):
        put(addr,C.halfwords(0x6000,0x0010))
    put(0xff803db0,b'\x01\0\0\0')
    put(0xff803b74,pack('<I',route))
    for site in isr.ROUTES:put(site,isr.route_patch(live.DISPATCH_PROBE))
    a=(n,(106,116),127); z=(m,(95,32),127)
    # Explicitly bind the primary overlay addresses after the stock loader
    # since the desktop model cannot DMA to executable instruction SRAM.
    ctl+=start(1,n,*a[1])+pump()+start(2,m,*z[1])+pump()+engine.bind_factory(engine.preset(m))
    pcm=make_input(frames);size=len(pcm)
    image[live.realtime.INPUT]=pcm
    image[live.factory.METER]=pack('<2I',0,live.TRACE)
    ctl+=C.call(live.factory.RUN_CHAIN)+C.readout(((live.factory.METER,8),))+C.halfwords(0x6000,C.HALT)
    program={'run':(live.factory.RUN_CHAIN,live.realtime.runner_asm(size,'')),
             'tap':(live.DISPATCH_PROBE,live.trace_dispatch(isr.BASE))}
    out=bench.run(engine,image,ctl,program,frames,4*size+8)
    peak,end=unpack_from('<II',out,4*size)
    assert end==live.TRACE+size*2
    ref=b''.join(out[offset:offset+8] for offset in range(0,size*2,16))
    final=b''.join(out[offset+8:offset+16] for offset in range(0,size*2,16))
    for voice in (a,z):ref=bench.independent(engine,voice,ref,rate)
    bench.compare_bytes((n,m),final,ref)
    print('PASS native UART',n,m,route,frames,sum(bool(x) for x, in iter_unpack('<i',final)),peak)
    if timing:
        for site in isr.ROUTES:put(site,b.patches[site])
        dma_timing.test(engine,image,ctl,put,size,'',out[2*size:4*size],(0xcd8000,))
if __name__=='__main__':
    print('hashes',target()[1].hashes)
    if len(sys.argv)>1:
        joint(*map(int,sys.argv[1:]),timing=True)
    else:
        for route in range(4):
            for a,z in ((52,75),(75,52)):joint(a,z,route,512)
        for a,z in [(1,34),(34,1),(14,63),(78,79),(85,33),(86,85),(33,79),(79,33)]:
            joint(a,z,3,1024,timing=(a in (33,79,86)))
