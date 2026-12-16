"""T4 standalone live latch: copy 52, then select ordinary 75 as stage two.

Only the designated program transition consumes the arm flag.  Keep all native
single-program code, including the complete L1 five-slot processor.  The private
processor substitutes two-lane operations in its own *prefix*, then tail-jumps
into the shared unmodified L1 epilogue.  No allocations or full-bank copies in
the audio callback.  Firmware packing and checksums belong to the caller.
"""
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack_from
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
LAB = ROOT / '效果器分析' / '效果引擎'
from side import asm, call, direct_jump, replace
from extract_dsp_region import extract_region

BASE = 0xe79100
SIZE = 3200
DATA, WORK = 0xff800000, 0xff900000
A = 0x500000
W = A + 0x27e8 - 0x80
TAIL = 0x530000
HISTORY = 0x20431c
SLOT = 0xbb800
ORIGINAL_TAIL = HISTORY + 5*SLOT
MIX = 0xffa03276
ROUTES = (0xe9e4da, 0xe9e51a, 0xe9e586, 0xe9e618)
assert ORIGINAL_TAIL == 0x5adb1c
assert HISTORY+4*SLOT <= A < W < W+0x13b0 <= TAIL < TAIL+384000 <= ORIGINAL_TAIL

def load(reg, value):
    return f"{reg}.L={value&65535}; {reg}.H={value>>16};"

def lookup():
    # Reuse the *verified* list, not a sweep of values that happen to look
    # like pointers (several filter coefficients do).
    if str(LAB) not in sys.path:
        sys.path.append(str(LAB))
    from check_dual_realtime import pointer_offsets
    offsets = sorted(pointer_offsets(52))
    assert len(offsets)==len(set(offsets))==616
    # Encode 4-byte strides, 255 means continue without patching yet.
    result=bytearray()
    prev=0
    for off in offsets:
        assert off%4 == 0 and prev<off<W-A+0x13b0
        step=(off-prev)//4
        while step>=255:
            step-=255
            result.append(255)
        result.append(step)
        prev=off
    result.append(0)
    return bytes(result)

def prefix(raw):
    # The only relative branches inside the three changed ranges target
    # their own end. All other branches in this prefix are entirely local.
    # P4 is dead on entry to 3616 (first instruction P4=I1).
    data=bytearray(extract_region(raw,2,MIX,0xffa03616-MIX))
    assert extract_region(raw,2,0xffa03616,2)==bytes.fromhex('a132')
    patch=asm((LAB/'dual_active_slots.S').read_text())
    for start,end in ((0x3334,0x33e8),(0x3444,0x3456),(0x3536,0x3616)):
        data[start-0x3276:end-0x3276]=patch[start-0x3334:end-0x3334]
    data+=asm('.text\n'+load('P4',0xffa03616)+' JUMP(P4);\n')
    return bytes(data)

def relocate(program, base, jumps, calls):
    for method,targets in ((direct_jump,jumps),(call,calls)):
        for key,target in targets.items():
            mark=pack('<HH',0xdead,key)
            assert program.count(mark)==1
            i=program.index(mark)
            program[i:i+4]=method(base+i,target)
    return bytes(program)

def code(base, table, kernel):
    def mark(number):return f'.short 0xdead,{number}\n'
    # Entry and exit replace factory prologue/epilogue, preserving caller's
    # register convention. Each ROM service has its own identifiable prefix.
    return f'''
.text
{mark(10)}
LINK 0;
[--SP]=(R7:4,P5:3);
SP+=-32;
{load('P5',base)}
R4=[P5];
R1=0; [P5]=R1;
R3=[P5+4]; [P5+4]=R1;
[P5+12]=R1;
R2=[P5+8];
R1=R0; R1+=1; [P5+8]=R1;
CC=R3==0; IF CC JUMP fresh;
R7=R0; R6=0; CALL slots; R0=R7;
JUMP single;
fresh:
CC=R4==1; IF CC JUMP armed;
CC=R4==2; IF !CC JUMP single;
armed:
R3=52; CC=R2==R3; IF !CC JUMP single;
R3=74 (X); CC=R0==R3; IF !CC JUMP single;
{load('P0',0xe938a4+12+0x28e)}
R2=B[P0] (Z); R3=9; CC=R2==R3; IF !CC JUMP single;
R2=B[P0+74] (Z); R3=35; CC=R2==R3; IF !CC JUMP single;
{load('P0',0xff900098)}
R2=[P0]; CC=R2==0; IF CC JUMP single;
/* Freeze snapshot. Only the data copy is protected. Loader/OS sleeps
   must still have access to the ordinary graph while loading stage B. */
R2=2; [P5+12]=R2; SSYNC;
{load('P0',DATA+0x3c0)}
{load('P1',A+0x3c0)}
P2={(0x27e8-0x3c0)//4} (X);
LSETUP(rd0,wr0) LC0=P2;
rd0: R0=[P0++];
wr0: [P1++]=R0;
{load('P0',WORK+0x80)}
P2={(0x13b0-0x80)//4} (X);
LSETUP(rd1,wr1) LC0=P2;
rd1: R0=[P0++];
wr1: [P1++]=R0;
{load('P0',ORIGINAL_TAIL)}
{load('P1',TAIL)}
{load('P2',384000//4)}
LSETUP(rd2,wr2) LC0=P2;
rd2: R0=[P0++];
wr2: [P1++]=R0;
R2=1; [P5+12]=R2; SSYNC;
/* Rebase the known data, work, and tail fields. */
{load('P3',A)}
{load('P2',table)}
{load('R0',DATA)}
{load('R1',WORK)}
{load('R2',A)}
{load('R3',W)}
R4=0x27e8 (X); R7=0x13b0 (X);
{load('P4',ORIGINAL_TAIL)}

R6=255 (X);
next:
R5=B[P2++] (Z);
P0=R5; P3=P3+(P0<<2);
CC=R5==R6; IF CC JUMP next;
CC=R5==0; IF CC JUMP done;
R5=[P3]; R6=R5-R0;
CC=R6<R4 (IU); IF !CC JUMP work;
R5=R6+R2; JUMP store;
work: R6=R5-R1; CC=R6<R7 (IU); IF !CC JUMP tail;
R5=R6+R3; JUMP store;
tail:
/* Already-running 52 has six live MDMA tail cursors in addition to
   its three address pairs, unlike a never-started factory graph. */
R6=P4; R6=R5-R6;
[--SP]=R4;
{load('R4',384000)}
CC=R6<R4 (IU); R4=[SP++];
IF !CC JUMP store;
{load('R6',ORIGINAL_TAIL-TAIL)}
R5=R5-R6;
store: [P3]=R5; R6=255 (X); JUMP next;
done:
/* Module 9 normally runs in an L1 instruction overlay. Module 35 uses
   five L1 coefficient-table aliases. Both can be reclaimed by program
   75, so bind the frozen instance to their factory backing addresses. */
{load('P0',A+0x83c)}
{load('R0',0xb1c644)}
[P0]=R0;
{load('P0',A+0x13fc+43*4)}
{''.join(load('R0',v)+' [P0++]=R0;' for v in (0xb140d8,0xb1415c,0xae09f4,0xb14390,0xae0ae8))}
{load('R2',ORIGINAL_TAIL-TAIL)}
{''.join(load('P0',addr)+' R0=[P0]; R1=[P0+4]; R0=R0-R2; R1=R1-R2; [P0]=R0; [P0+4]=R1;' for addr in (A+0xb04,A+0x1d94,W+0xe88))}
{''.join(load('P0',A+start)+' '+load('R0',A+start+8*12)+' [P0+12]=R0; '+load('R0',flags)+' [P0+140]=R0;' for start,flags in ((0x3c0,0x10005),(0x570,0x10007)))}
R6=2; CALL slots;
R0=74 (X);
single:
{mark(1)}
/* Preserve the loader's expected existing slot addresses as well as the
   returned base. Leave the fifth slot unused while the pair is active. */
slots:
{load('P0',WORK+0xd90+12)}
R1=0;
{load('R2',SLOT)}
{load('R3',HISTORY)}
P1=4;
LSETUP(idx,advance) LC0=P1;
idx: R4=R6^R1; R4*=R2; R4=R4+R3;
[P0]=R4; P0+=40;
advance: R1+=1;
RTS;
{mark(11)}
{load('P5',base)}
R1=[P5+12]; CC=R1==1; IF !CC JUMP finished;
R1=0; [P5+12]=R1;
{load('P0',0xe938a4+12+0x28e)}
R2=B[P0] (Z); R3=37; CC=R2==R3; IF !CC JUMP finished;
{''.join(load('P0',DATA+start+332)+' '+load('R1',flags)+' [P0]=R1;' for start,flags in ((0x3c0,0x10005),(0x570,0x10007)))}
/* New stage inherits the stock 100% dial default. Deferred 6e may
   have arrived before the program worker ran on another thread. */
[SP+20]=R0; R0=127 (X);
{mark(5)}
R0=[SP+20]; SSYNC; R1=1; [P5+4]=R1;
finished:
SP+=32;
(R7:4,P5:3)=[SP++];
UNLINK;
RTS;
{mark(12)}
/* Called instead of ad50c8 from the two sites within ade95a. */
{load('P1',base)}
R2=[P1+12]; CC=R2==1; IF !CC JUMP regular;
CC=R0<4 (IU); IF !CC JUMP regular;
R2=2; R0=R0^R2;
regular:
{mark(2)}
{mark(13)}
{load('P1',base)}
R2=[P1+12]; CC=R2==1;
{load('R2',5*SLOT)}
IF !CC JUMP full;
{load('R2',2*SLOT)}
full:
{mark(3)}
{mark(14)}
/* Generic path remains in L1 and runs all five slots. During the small
   snapshot window the output follows the input instead of a torn graph. */
{load('P1',base)}
R2=[P1+4]; CC=R2==1; IF CC JUMP pair;
R2=[P1+12]; CC=R2==2; IF CC JUMP dry;
{load('P1',MIX)}
JUMP (P1);
dry:
{load('P0',DATA+0x908)}
R0=[P0]; R1=[P0+4]; [P0+16]=R0; [P0+20]=R1;
RTS;
pair:
LINK 12;
{load('P0',DATA+0x908)}
{load('P1',A+0x908)}
R0=[P0]; R1=[P0+4]; [P1]=R0; [P1+4]=R1;
{load('R0',A+0x720)}
{load('R1',W+0xe8)}
{load('P1',kernel)}
CALL (P1);
{load('P0',DATA+0x908)}
{load('P1',A+0x908)}
{load('P2',base)}
R0=[P1+16]; R1=[P1+20];
[P0]=R0; [P0+4]=R1; [P2+16]=R0; [P2+20]=R1;
{load('R0',DATA+0x720)}
{load('R1',WORK+0xe8)}
{load('P1',kernel)}
CALL (P1);
{load('P0',DATA+0x908)}
{load('P2',base)}
R0=[P0+16]; R1=[P0+20]; [P2+24]=R0; [P2+28]=R1;
UNLINK;
RTS;
{mark(15)}
/* B6 78 7E C6 4A B6 6E 64. C6 is queued while 6E is synchronous.
   Defer exactly the first full-scale 6E reset when 52 is armed. */
{load('P0',base)}
R1=[P0]; CC=R1==1; IF !CC JUMP depth;
R1=[P0+8]; R2=52; CC=R1==R2; IF !CC JUMP depth;
R2=127 (X); CC=R0==R2; IF !CC JUMP depth;
{load('P1',0xff900098)}
R2=[P1]; CC=R2==0; IF CC JUMP depth;
R1=2; [P0]=R1; RTS;
depth:
{mark(4)}
''' 

def layout(raw,base=BASE):
    table=lookup()
    kernel=prefix(raw)
    k=base+32
    t=k+len(kernel)
    c=(t+len(table)+3)&~3
    program=bytearray(asm(code(base,t,k)))
    entries={}
    for i in range(10,16):
        mark=pack('<HH',0xdead,i)
        assert program.count(mark)==1
        off=program.index(mark)
        entries[i]=c+off+4
        program[off:off+4]=bytes(4)
    fixed=relocate(program,c,{1:0xadee94,2:0xad50c8,3:0xade9e0,4:0xade4aa},{5:0xade4aa})
    payload=(bytes(32)+kernel+table).ljust(c-base,b'\0')+fixed
    return payload.ljust((len(payload)+3)&~3,b'\0'),entries

def dsp(raw,base=BASE):
    assert isinstance(raw,bytearray)
    payload,entry=layout(raw,base)
    assert len(payload)<=SIZE,len(payload)
    for address,orig,dest in (
        (0xadee8c,'00e80000e305066f',10),
        (0xadf1cc,'066da30501e800001000',11),
        (0xade9d8,'22e1009842e13a00',13)):
        old=bytes.fromhex(orig)
        replace(raw,address,old,direct_jump(address,entry[dest]).ljust(len(old),b'\0'))
    for address in (0xade9c4,0xadea46):
        replace(raw,address,call(address,0xad50c8),call(address,entry[12]))
    replace(raw,0xe9d6e0,call(0xe9d6e0,0xade4aa),call(0xe9d6e0,entry[15]))
    for address in ROUTES:
        replace(raw,address,asm('.text\n'+load('P1',MIX)+'\n'),asm('.text\n'+load('P1',entry[14])+'\n'))
    return payload
