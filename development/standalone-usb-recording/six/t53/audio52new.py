"""Run the actual T5.3 UART and DSP dispatch, including first-solo and combined FX."""
from candidate52 import isolated,candidate
from joint import *
from t5.panel.dsp.check_controller import send,stop,STATE,MODE,xy as move
from unique import select
from struct import unpack
import test_rolling
from concurrent.futures import ThreadPoolExecutor

def prepare(route=3):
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
    return image,put,ctl

def meta():
    return C.readout(((MODE,4),(STATE+8,4),(READY,4),(STATE+28,8)))

def listen(n,m=0,route=3,frames=512,source=1,other=2,dupe=False,traces=False):
    image,put,ctl=prepare(route)
    for site in isr.ROUTES:put(site,isr.route_patch(live.DISPATCH_PROBE))
    a=(n,(106,116),127); z=(m,(95,32),127)
    if source==0:
        ctl+=select(n)+send(0xc,106)+pump()+send(0xd,116)+pump()+send(0x5c,127)+pump()+send(0x6e,127)+pump()
    else:
        ctl+=start(source,n,*a[1])+pump()
    ctl+=engine.bind_factory(engine.preset(n))
    if dupe:
        ctl+=start(other,n,*z[1])+pump()+move(other,21,6)+pump()+stop(other)
    if m:
        ctl+=start(other,m,*z[1])+pump()
    pcm=make_input(frames);size=len(pcm)
    image[live.realtime.INPUT]=pcm
    image[live.factory.METER]=pack('<2I',0,live.TRACE)
    ctl+=C.call(live.factory.RUN_CHAIN)+C.readout(((live.factory.METER,8),))+meta()+C.halfwords(0x6000,C.HALT)
    program={'run':(live.factory.RUN_CHAIN,live.realtime.runner_asm(size,'')),
             'tap':(live.DISPATCH_PROBE,live.trace_dispatch(isr.BASE))}
    out=bench.run(engine,image,ctl,program,frames,4*size+28)
    peak,end,mode,owners,copied,pm,sm=unpack_from('<7I',out,4*size)
    assert end==live.TRACE+size*2
    assert mode==(2 if m else 0) and copied==int(bool(m)),(n,m,mode,owners,copied)
    assert owners&65535==((source+1 if source else 0)|((other+1 if m else 0)<<8)),(source,other,n,m,hex(owners))
    ref=b''.join(out[offset:offset+8] for offset in range(0,size*2,16))
    final=b''.join(out[offset+8:offset+16] for offset in range(0,size*2,16))
    first=bench.independent(engine,a,ref,48000)
    ref=first
    if m:
        shifted=b''.join(pack('<i',s>>2) for s, in iter_unpack('<i',first))
        second=bench.independent(engine,z,shifted,48000)
        ref=bytearray()
        envelope=loss=0
        for l,r in zip(iter_unpack('<ii',first),iter_unpack('<ii',second)):
            envelope=max(1<<23,envelope-(envelope>>12),min(2147483647,max(map(abs,l))))
            den=(min(2147483647,max(map(abs,r)))>>16)+1
            gain=min(32767,(envelope>>1)//den)
            loss=max(32767-gain,loss-(loss>>11)-1)
            ref+=pack('<ii',*(r if not loss else [(x*(32767-loss))>>15 for x in r]))
    bench.compare_bytes((n,m),final,ref)
    signal=sum(bool(x) for x, in iter_unpack('<i',final))
    print('PASS',n,m,'route',route,'src',source,other,'duplicate',dupe,'frames',frames,'out',signal,'peak',peak,flush=True)
    return signal

def states():
    image,put,ctl=prepare()
    queue=start(1,34)+pump()+meta()+move(1,63,0)+pump()+meta()
    queue+=start(3,52)+pump()+meta()+start(2,52)+pump()+stop(2)+meta()
    queue+=stop(1)+meta()+start(2,75)+pump()+meta()+stop(3)+meta()+stop(2)+meta()
    ctl+=queue+start(4,52)+pump()+meta()+stop(4)+meta()+C.halfwords(0x6000,C.HALT)
    rows=list(iter_unpack('<5I',run(image,ctl,500000000)))
    print('stage states',[(m,hex(o),c) for m,o,c,p,s in rows])
    assert [(m,o&0xffff,c) for m,o,c,p,s in rows]==[(0,2,0),(0,2,0),(2,0x402,1),(2,0x402,1),(3,0x400,1),(6,0x403,1),(0,3,1),(0,0,1),(0,5,1),(0,0,1)]
    assert rows[1][3]==0x21003f02 and rows[2]==rows[3]
    print('PASS re-order, duplicate, independent release and rearm')
def single(n):
    img,put,ctl=prepare()
    source=1+n%8
    ctl+=start(source,n,64,52)+pump()+meta()+start(0,n)+pump()+meta()+move(0,110,32)+pump()+stop(0)+meta()
    ctl+=move(source,22,75)+pump()+meta()+stop(source)+meta()+C.halfwords(0x6000,C.HALT)
    rows=list(iter_unpack('<5I',run(img,ctl,130000000)))
    assert len(rows)==5 and rows[0]==rows[1]==rows[2]
    assert all(m==c==0 and o&65535==source+1 and p>>24==n-1 for m,o,c,p,s in rows[:4]),(n,rows)
    assert rows[3][3]&0xffffff==(75<<16|22<<8|source+1) and rows[4][1]&65535==0
    return n
def enumerate_fx():
    fixture(True,48000);fixture(False,48000)
    verify=__import__('verify')
    with ThreadPoolExecutor(3) as pool:
        assert len(list(pool.map(single,range(1,87))))==86
        print('PASS 86/86 single owners, primary only, no duplicate or hidden launch, XY, release')
        results=list(pool.map(verify.compare,range(1,87)))
    assert all(r[1]=='MATCH' for r in results),[r for r in results if r[1]!='MATCH']
    print('PASS 86/86 independent alternate context comparison',sum(r[3]=='signal' for r in results),'nonzero')
    for n in test_rolling.PROGRAMS:
        u,v=test_rolling.trial(n,False),test_rolling.trial(n,True)
        assert u[3:]==v[3:] and u[3]>1000
        print('PASS looper',n,u[3:])
from build53 import candidate,isolated
if __name__=='__main__':
    with isolated():
        b,c=candidate()
        print('T5.3 DSP',c.hashes)
        if 'short' in sys.argv:
            states()
            listen(52);listen(34,source=3,dupe=True);listen(52,75);listen(1,34,other=0)
        if 'full' in sys.argv:
            check_copy(); states()
            for n,s in zip([1,34,14,42,63,48,52,75],[1,2,3,4,5,6,7,8]):
                assert listen(n,source=s,other=0,dupe=True,frames=2048)
            for n,m in [(52,75),(75,52),(34,1),(1,34),(79,33),(33,79)]:
                assert listen(n,m,frames=32768 if 79 in [n,m] else 2048)
            for r in range(4):
                x=listen(1,34,route=r,source=1,other=0,frames=1024)
                y=listen(1,34,route=r,source=0,other=2,frames=1024)
                assert bool(x)==bool(y)==bool(r),(r,x,y)
            print('PASS standalone first & second real audio')
        if 'all' in sys.argv:enumerate_fx()
