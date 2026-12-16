from verify import *
def trial(n,frames=8192,pre=32768,x=106,y=116):
    seq=[]
    for alt in [False,True]:
        g=fixture(alt,48000).copy()
        g[0x100000]=source(pre*2)[:8*pre]+bytes(8*frames)
        c=init()+(load_shadow(n,x,y)+C.call(ENTRY+32) if alt else d.preset(engine,n,(x,y),127)+xy(x,y,False,lambda v:v))
        c+=step(0,pre)+(move_shadow(x,y) if alt else xy(x,y,True,lambda v:v))
        c+=C.constant(0,0x100000+8*pre)+C.constant(1,frames)+C.constant(2,0x4000000)+C.call(0x50000)
        seq.append(run(g,c+readout(frames//2)+C.halfwords(0x6000,C.HALT),1200000000))
    a,b=seq
    return n,a==b,sum(x!=0 for x, in iter_unpack('<i',a)),sum(x!=0 for x, in iter_unpack('<i',b)),max(abs(x[0]-y[0]) for x,y in zip(iter_unpack('<i',a),iter_unpack('<i',b)))
if __name__=='__main__':
    import sys
    print(target()[1].hashes)
    fixture(True,48000);fixture(False,48000)
    with ThreadPoolExecutor(2) as p:
        for a in p.map(trial,map(int,sys.argv[1:])):print(*a,flush=True)
