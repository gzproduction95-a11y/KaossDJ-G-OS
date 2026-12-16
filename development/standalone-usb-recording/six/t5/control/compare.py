"""Compare samples rendered by relocated controllers to the stock DSP, identical events."""
from shadow import *
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from struct import unpack
import time
@lru_cache(None)
def frame_runner():
    return asm(f'''.text
LINK 0;
[--SP]=(R7:4,P5:3);
SP+=-12;
P3=R0; R7=R1; P4=R2;
{load('P5',0xff800908)}
frame:
R0=[P3++]; R1=[P3++];
[P5]=R0; [P5+4]=R1;
{load('P0',DATA+0x908)}
[P0]=R0; [P0+4]=R1;
{load('R0',0xff800720)}
{load('R1',0xff9000e8)}
{load('P1',0xffa03276)}
CALL (P1);
{load('R0',DATA+0x720)}
{load('R1',WORK+0xe8)}
{load('P1',0xffa03276)}
CALL (P1);
{load('P0',DATA+0x908)}
R0=[P0+16]; R1=[P0+20]; [P4++]=R0; [P4++]=R1;
R0=[P5+16]; R1=[P5+20]; [P4++]=R0; [P4++]=R1;
R7+=-1; CC=R7==0; IF !CC JUMP frame;
SP+=12;
(R7:4,P5:3)=[SP++];
UNLINK;
RTS;
''')
@lru_cache(None)
def readout(n):
    return asm(f'''.text
{load('P1',0x4000000)} {load('P0',n*16)}
LSETUP(rd,wr) LC0=P0;
rd: R0=B[P1++] (Z);
wr: OUTC R0;
''')
def test(n,count=128):
    g=image()
    g[0x50000]=frame_runner()
    g[0x100000]=make_input(count*4)
    def render(i):
        return C.constant(0,0x100000+i*8*count)+C.constant(1,count)+C.constant(2,0x4000000+i*16*count)+C.call(0x50000)
    c=setup()+d.preset(engine,n,(106,116),127)+prepare(n,106,116)
    c+=render(0)
    for step,(x,y,p) in enumerate([(63,17,True),(63,17,False),(10,60,True)],1):
        c+=xy(x,y,p,lambda v:v)+xy(x,y,p)+render(step)
    c+=readout(4*count)+C.halfwords(0x6000,C.HALT)
    out=run(g,c,25000000+count*4*30000)
    assert len(out)==count*64
    countsignal=0
    for k,(a,b,x,y) in enumerate(iter_unpack('<4i',out)):
        if a or b:countsignal+=1
        if (a,b)!=(x,y):return (n,'mismatch',k,(a,b),(x,y))
    return (n,'PASS',countsignal)
def check(n):
    try:return test(n)
    except Exception as e:return n,'FAIL',str(e)[-240:]
if __name__=='__main__':
    import sys
    image();frame_runner();readout(512)
    numbers=list(map(int,sys.argv[1:])) or range(1,121)
    with ThreadPoolExecutor(3) as p:
        for row in p.map(check,numbers):print(*row,flush=True)
