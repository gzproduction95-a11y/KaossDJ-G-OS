"""Fresh-run differential tests for each program, excluding shared PRNG sequencing."""
from compare import *
from functools import partial
@lru_cache(None)
def player(delta):
    base=0xff800000 if not delta else DATA
    w=0xff900000 if not delta else WORK
    return asm(f'''.text
LINK 0;
[--SP]=(R7:4,P5:3);
SP+=-12;
P3=R0; R7=R1; P4=R2;
{load('P5',base+0x908)}
frame:
R0=[P3++]; R1=[P3++]; [P5]=R0; [P5+4]=R1;
{load('R0',base+0x720)}
{load('R1',w+0xe8)}
{load('P1',0xffa03276)}
CALL (P1);
R0=[P5+16]; R1=[P5+20]; [P4++]=R0; [P4++]=R1;
R7+=-1; CC=R7==0; IF !CC JUMP frame;
SP+=12;
(R7:4,P5:3)=[SP++];
UNLINK;
RTS;
''')
def render(n,alt,frames,x=106,y=116):
    g=image()
    # On a blank simulator, filling a new 3.84 MB history with zeros is a no-op.
    # First load only. No such shortcut for reloads.
    g[0xad3000][0xade9e2-0xad3000:0xade9e6-0xad3000]=bytes(4)
    inp=make_input(frames*4)
    g[0x50000]=player(alt);g[0x100000]=inp
    alias=new if alt else lambda v:v
    c=setup()+(prepare(n,x,y) if alt else d.preset(engine,n,(x,y),127))
    for k,(u,v,gate) in enumerate([(x,y,1),(63,17,1),(63,17,0),(10,60,1)]):
        if k:c+=xy(u,v,gate,alias)
        c+=C.constant(0,0x100000+k*8*frames)+C.constant(1,frames)+C.constant(2,0x4000000+k*8*frames)+C.call(0x50000)
    c+=readout(2*frames)+C.halfwords(0x6000,C.HALT)
    return run(g,c,15000000+frames*4*18000)
def diff(n,frames=128):
    try:
        a=render(n,False,frames);b=render(n,True,frames)
        assert len(a)==len(b)==frames*32
        if a==b:return (n,'MATCH',len(a)//8, 'zero' if not any(a) else 'signal')
        i=next(i for i,(v,w) in enumerate(zip(a,b)) if v!=w)//8
        e=max(abs(x[0]-y[0]) for x,y in zip(iter_unpack('<i',a),iter_unpack('<i',b)))
        return n,'difference',i,e
    except Exception as e:return n,'error',str(e)[:150]
if __name__=='__main__':
 import sys
 image();player(False);player(True);readout(256)
 with ThreadPoolExecutor(3) as p:
    for result in p.map(diff,list(map(int,sys.argv[1:])) or range(1,121)):print(*result,flush=True)
