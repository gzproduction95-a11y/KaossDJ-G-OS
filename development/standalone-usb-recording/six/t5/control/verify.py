"""Execute the production shadow entry points against native independent audio."""
from loader import *
from independent import player,readout,ThreadPoolExecutor
from t5.storage.spi import BASE_RANGES
from t5.storage import release
from functools import lru_cache
from hashlib import sha256

@lru_cache(None)
def target():
    b=build()
    c=release.build(b.blocks,b.patches)
    return b,c
@lru_cache(None)
def fixture(alt,rate):
    b,c=target()
    g={a:bytearray(z) for a,z in engine.fixture.sections.items()}
    g[4]=bytearray(extract_region(raw,2,4,0x1ffc))
    if alt:
        for a,z in BASE_RANGES:
            if a>=0xe78000:g[a]=bytearray(extract_region(c.dsp,2,a,z-a))
        g[0xad3000]=bytearray(extract_region(c.dsp,2,0xad3000,0x54150))
        for a,z in b.blocks.items():
            g[a]=extract_region(c.dsp,2,a,z if isinstance(z,int) else len(z))
        assert all(not any(g[a]) for a,z in b.blocks.items() if isinstance(z,int))
    d.prepare_graph(g,rate)
    if alt:
        optimized=0xcd8000
        # Intercept only memory-mapped DMA accesses in the optimized graph.
        g[optimized]=bytearray(g[optimized])
        for site,fixture_pc,width in ((0xffa0340e,0x51000,20),(0xffa034ae,0x51040,32)):
            off=site-isr.MIX
            assert bytes(g[optimized][off:off+width])==extract_region(raw,2,site,width)
            g[optimized][off:off+width]=fx.branch_to_fixture(optimized+off,fixture_pc,width)

    if not alt:
        # Fresh, unallocated stock bank is guaranteed zero in this run only.
        g[0xad3000][0xade9e2-0xad3000:0xade9e6-0xad3000]=bytes(4)
    g[0x50000]=player(alt)
    return g

def init():
    return C.constant(14,C.STACK-128)+C.call(0xad517c)+C.call(0xadebda)+C.call(0xffa09db0,12000)
def load_shadow(n,x=106,y=116):
    return C.constant(0,n-1)+C.constant(1,x)+C.constant(2,y)+C.call(ENTRY)
def move_shadow(x,y):
    return C.constant(0,x)+C.constant(1,y)+C.call(ENTRY+16)
def step(i,count):
    return C.constant(0,0x100000+i*8*count)+C.constant(1,count)+C.constant(2,0x4000000+i*8*count)+C.call(0x50000)
@lru_cache(None)
def source(count):
    return make_input(count)
def performance(n,alt,frames=128,rate=48000,dirty=False):
    g=fixture(alt,rate).copy()
    g[0x100000]=source(frames*4)
    ctl=init()
    if dirty:
        assert alt
        ctl+=load_shadow(73)+step(0,frames)+C.call(ENTRY+32)
    ctl+=(load_shadow(n) if alt else d.preset(engine,n,(106,116),127))
    for k,(u,v,gate) in enumerate([(106,116,1),(63,17,1),(63,17,0),(10,60,1)]):
        if k:
            if alt:ctl+=move_shadow(u,v) if gate else C.call(ENTRY+32)
            else:ctl+=xy(u,v,gate,lambda a:a)
        ctl+=step(k,frames)
    ctl+=readout(2*frames)+C.halfwords(0x6000,C.HALT)
    return run(g,ctl,50000000+frames*4*27000)
def compare(n,frames=128,rate=48000,dirty=False):
    try:
        a=performance(n,False,frames,rate)
        b=performance(n,True,frames,rate,dirty)
        assert len(a)==len(b)==frames*32
        if a==b:return n,'MATCH',frames*4,'signal' if any(a) else 'zero',sha256(a).hexdigest()[:16]
        i=next(i for i,(v,w) in enumerate(zip(a,b)) if v!=w)//8
        e=max(abs(x[0]-y[0]) for x,y in zip(iter_unpack('<i',a),iter_unpack('<i',b)))
        return n,'difference',i,e
    except Exception as e:return n,'error',str(e)[:180]
def check_copy():
    g=fixture(True,48000).copy()
    c=init()+load_shadow(52)
    pieces=list(code().items())
    for a,z in pieces:
        c+=asm(f""".text
{load("P1",a)} {load("P0",len(z))}
LSETUP(rd,wr) LC0=P0;
rd: R0=B[P1++] (Z);
wr: OUTC R0;
""")
    r=run(g,c+C.halfwords(0x6000,C.HALT),40000000)
    for a,z in pieces:
        b=r[:len(z)];r=r[len(z):]
        if b!=z:
            print('relocation mismatch',hex(a),len(b),[(hex(a+i),x,y) for i,(x,y) in enumerate(zip(z,b)) if x!=y][:4])
            raise AssertionError(hex(a))
    print('verified runtime relocation',sum(len(z) for a,z in pieces))
if __name__=='__main__':
    import argparse,functools
    parser=argparse.ArgumentParser()
    parser.add_argument('ids',type=int,nargs='*')
    parser.add_argument('--frames',type=int,default=128)
    parser.add_argument('--rate',type=int,default=48000)
    parser.add_argument('--warm',action='store_true')
    opts=parser.parse_args()
    print('sha256',target()[1].hashes)
    fixture(True,opts.rate);fixture(False,opts.rate)
    check_copy()
    with ThreadPoolExecutor(3) as pool:
        method=functools.partial(compare,frames=opts.frames,rate=opts.rate,dirty=opts.warm)
        for record in pool.map(method,opts.ids or range(1,87)):
            print(*record,flush=True)
