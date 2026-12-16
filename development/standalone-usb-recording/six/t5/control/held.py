from verify import *
def held(n,frames=98304):
    x,y=103,121
    seq=[]
    for alt in (False,True):
        g=fixture(alt,48000).copy()
        g[0x100000]=source(frames)
        c=init()+(load_shadow(n,x,y) if alt else d.preset(engine,n,(x,y),127))
        c+=step(0,frames)+readout(frames//2)+C.halfwords(0x6000,C.HALT)
        seq.append(run(g,c,1950000000))
    a,b=seq
    assert len(a)==len(b)==frames*8
    return n,a==b,sum(x!=0 for x, in iter_unpack('<i',a)),max(abs(x[0]-y[0]) for x,y in zip(iter_unpack('<i',a),iter_unpack('<i',b)))
if __name__=='__main__':
    import sys
    print(target()[1].hashes)
    fixture(True,48000);fixture(False,48000)
    with ThreadPoolExecutor(2) as p:
        for a in p.map(held,map(int,sys.argv[1:])):print(*a,flush=True)
