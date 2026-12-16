"""Provide prior audio to the retrospective loopers, even on their first touch."""
from t5.engine import isr
from side import asm
load=isr.load
RING=0xfc0000
HEAD=0xcc902c
COUNT=61440
PROGRAMS=(66,77,80,83)

def dispatch(legacy,**engines):
    # Leave both two-voice paths untouched. Record the active FX bus only
    # while a new voice can still be launched.
    source=isr.dispatch_source(legacy_graph=legacy,**engines)
    site='legacy:\n'+load('P1',legacy)+'\nJUMP (P1);'
    assert source.count(site)==1 and source.count('done:\nUNLINK;')==1
    source=source.replace(site,'legacy:\nLINK 12;\n'+load('P1',legacy)+'\nCALL(P1);\nJUMP record;')
    source=source.replace('done:\nUNLINK;',f"""record:
{load('P0',isr.DATA+0x918)}
R0=[P0]; R1=[P0+4];
R2=PACK(R1.H,R0.H);
{load('P1',HEAD)}
R0=[P1]; P2=R0;
{load('P0',RING)}
P0 = P0 + (P2 << 2);
[P0]=R2;
R0+=1; R0=R0.L (Z); [P1]=R0;
R1=[P1+4]; R2={COUNT} (Z);
R1+=1; R1=MIN(R1,R2); [P1+4]=R1;
done:
UNLINK;""")
    code=asm(source);code=code.ljust((len(code)+3)&~3,b'\0')
    return isr.Layout(code+asm(isr.prune_shadow_source()),isr.BASE,isr.BASE+len(code))

def primer():
    return f"""
prime_primary:
{load('R1',0xff900d90)}
JUMP prime;
prime_shadow:
{load('R1',0xcc4d90)}
prime:
/* R0 = zero-based preset. Bank 1 contains the left/right recording on
   77, 80, 83. 66 records backwards and has swapped channel halves. */
P0=R1;
R1=65 (X); CC=R0==R1; IF CC JUMP reverse;
R1=76 (X); CC=R0==R1; IF CC JUMP forward;
R1=79 (X); CC=R0==R1; IF CC JUMP forward;
R1=82 (X); CC=R0==R1; IF !CC JUMP no_prime;
forward:
P0+=40;
P1=[P0+12];
{load('P2',384000)}
P1=P1+P2; P2=P1+P2; P1+=-2; P2+=-2;
R1=-2; JUMP begin_prime;
reverse:
P2=[P0+12];
{load('P1',384000)}
P1=P1+P2; R1=2;
begin_prime:
[--SP]=(R7:4,P5:3);
P5=R1;
{load('P0',HEAD)}
R7=[P0+4]; R6=[P0];
CC=R7==0; IF CC JUMP empty;
{load('P3',RING)}
P4=R7;
LSETUP(again,advance) LC0=P4;
again: R6+=-1;
R6=R6.L (Z); P0=R6;
P0 = P3 + (P0 << 2);
R0=[P0];
W[P1]=R0.L; R0>>=16; W[P2]=R0.L;
P1=P1+P5;
advance: P2=P2+P5;
empty:
(R7:4,P5:3)=[SP++];
no_prime:
RTS;
"""
