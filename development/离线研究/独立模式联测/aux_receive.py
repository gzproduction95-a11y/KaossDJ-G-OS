"""Blackfin algorithm microbenchmark. Readers must ignore buffers unless status is one."""
from envlab import HERE,SIM,ASM,OBJCOPY
from check_dsp_mix import make_elf,halfwords,HALT,run_elf,ENTRY,SIM_OPTIONS
from check_dsp_trace_observer import load,assemble
from struct import pack,unpack_from
from pathlib import Path
from tempfile import TemporaryDirectory
from functools import lru_cache
from random import Random
from aux_wire import send,match,enc,dec
import zlib
BASE=0x520000
LANE=BASE+32
WIRE=BASE+640
BODY=BASE+896
TABLE=0x530000

def program():
    # COBS with a known 235-byte record. Reject missing delimiter, interior zero,
    # non-terminal run, stale ordinal, bad control length, invalid CRC and wrong tags.
    body=f""".text
R0=SYSCFG; BITSET(R0,1); SYSCFG=R0;
R7=CYCLES;
{load('P0',WIRE)} {load('P1',BODY)}
R1=B[P0++] (Z); CC=R1==0; IF CC JUMP bad;
R2=233 (Z);
unpack:
R0=B[P0++] (Z); CC=R0==0; IF CC JUMP bad;
R1+=-1; CC=R1==0; IF !CC JUMP plain (BP);
R1=R0; R0=0;
plain: B[P1++]=R0;
R2+=-1; CC=R2==0; IF !CC JUMP unpack (BP);
R0=B[P0] (Z); CC=R0==0; IF !CC JUMP bad;
CC=R1==1; IF !CC JUMP bad;
{load('P0',BASE)} {load('P1',BODY)}
R4=[P0]; R0=[P1++]; CC=R4==R0; IF !CC JUMP bad;
R0=B[P1] (Z); R1=8; CC=R1<R0 (IU); IF CC JUMP bad;
{load('P2',TABLE)} R3=-1;
"""
    for p,n in [(LANE,576),(BODY,229)]:
        body+=f"""{load('P0',p)} P3={n} (Z);
LSETUP (start{n}, end{n}) LC0=P3;
start{n}: R1=B[P0++] (Z);
R1=R1^R3; R1=R1.B (Z); R1<<=2; P1=R1; P1=P1+P2;
R1=[P1]; R3>>=8;
end{n}: R3=R3^R1;
"""
    body+="""
R3=~R3;
.rept 4
R1=B[P0++] (Z); R0=R3.B (Z); CC=R0==R1; IF !CC JUMP bad;
R3>>=8;
.endr
R1=12; R4*=R1;
"""
    body+=f"""{load('P0',LANE)} {load('P1',BODY+13)}
R5=12; R6=3;
bank:
R2=R4;
.rept 2
R3=B[P1++] (Z);
.rept 2
.rept 2
R0=B[P0] (Z); R1=R0^R2; R1=R1&R6; CC=R1==0; IF !CC JUMP bad;
R1=R3&R6; BITCLR(R0,0); BITCLR(R0,1); R0=R0|R1; B[P0]=R0;
P0+=3; R2>>=2; R3>>=2;
.endr
P0+=6;
.endr
.endr
R4+=1; R5+=-1; CC=R5==0; IF !CC JUMP bank (BP);
R0=1; JUMP done;
bad: R0=0;
done: R1=CYCLES; R1=R1-R7;
{load('P0',BASE)} [P0]=R0; [P0+4]=R1;
"""
    for p,n in [(BASE,8),(LANE,576),(BODY,233)]:
        body+=f"""{load('P0',p)} R2={n} (Z);
show{n}: R0=B[P0++] (Z); OUTC R0; R2+=-1; CC=R2==0; IF !CC JUMP show{n} (BP);
"""
    return body

@lru_cache(None)
def compiled():
    with TemporaryDirectory() as d:
        return assemble(program(),ASM,OBJCOPY,Path(d))+halfwords(HALT)

def crc(x):
    for _ in range(8):x=(x>>1)^(0xedb88320 if x&1 else 0)
    return x
lut=b''.join(pack('<I',crc(x)) for x in range(256))

def receive(seq,lane,wire):
    assert len(lane)==576 and len(wire)==235
    source=bytearray(1152)
    source[:4]=pack('<I',seq)
    source[32:608]=lane
    source[640:875]=wire
    elf=make_elf([('.main',ENTRY,compiled()),('.buffers',BASE,source),('.lut',TABLE,lut)])
    data=run_elf(SIM,SIM_OPTIONS,elf,817)
    valid,cycles=unpack_from('<II',data)
    if valid==0:return None,cycles
    assert valid==1 and cycles>0
    decks=data[8:584];body=data[584:]
    audio=b''.join(decks[12*i:12*i+12]+body[37+4*i:41+4*i] for i in range(48))
    return (audio,body[5:5+body[4]]),cycles

def check():
    rnd=Random(2026)
    speeds=[]
    for j in range(36):
        seq=(j-3)&0xffffffff
        audio=bytes(768) if j==0 else b'\xff'*768 if j==1 else rnd.randbytes(768)
        command=rnd.randbytes(j%9)
        lane,wire=send(seq,audio,command)
        out,clocks=receive(seq,lane,wire)
        assert out==(audio,command)==match(seq,lane,wire)
        speeds.append(clocks)
    flip=lambda x,n:x[:n]+bytes([x[n]^1])+x[n+1:]
    invalid=[(seq,lane,flip(wire,i)) for i in (0,1,12,23,90,231,234)]
    invalid.extend([(seq+1,lane,wire),(seq,flip(lane,575),wire),(seq,lane,bytes(235))])
    for i in (0,2,4):
        x=flip(lane,48*i);body=dec(wire[:-1])[:-4]
        invalid.append((seq,x,enc(body+pack('<I',zlib.crc32(body,zlib.crc32(x))))))
    for args in invalid:
        assert receive(*args)[0] is None and match(*args) is None
    print('PASS Blackfin decode',len(speeds),'valid',len(invalid),'rejected, bytes incl test output',len(compiled()),
          'LUT',len(lut),'sim cycles',min(speeds),max(speeds))
if __name__=='__main__':check()
