"""Instruction-level BF simulator counter, not hardware cycle certification."""
import stream
from verify import *
def profile(idx):
 code=asm(f""".text
 SP.L=0; SP.H=8; P5.L=0; P5.H=4; P0.L=0; P0.H=5;
 R7=0; R6=0; R5=0; R4=0; R3=0; R2=0; R0=2; SYSCFG=R0;
runstep:
 R0=W[P0++] (X); [--SP]=P0; [--SP]=(R7:2);
 R1=CYCLES; [--SP]=R1;
 CALL stream;
 R0=CYCLES; R1=[SP++]; R0=R0-R1;
 (R7:2)=[SP++]; P0=[SP++]; R7+=1;
 R6=MAX(R6,R0); R5=R5+R0;
 P2=2880 (X); P2=P2+P5; R1=[P2+28]; CC=R1==0; IF CC JUMP advance_time;
 CC=R4==0; IF CC R4=R7;
advance_time:
 R1=[P2+4]; R0=770 (X); CC=R0==R1; IF !CC JUMP again;
 R0=[P2+24]; CC=R0==0; IF !CC JUMP again;
 CC=R3==0; IF CC R3=R7;
again:
 R1=48000 (Z); CC=R1==R7; IF !CC JUMP runstep;
 .rept 4
 OUTC R6; R6>>=8;
 OUTC R5; R5>>=8;
 OUTC R4; R4>>=8;
 OUTC R3; R3>>=8;
 .endr
 R0=0; .short {HALT}
"""+stream.source())
 with pcm.open('rb') as f:
  f.seek(idx*96000)
  x=run(code,[(0x40000,stream.init(0x40000)),(0x50000,f.read(96000))],16)
  peak,total,t1,t2=[int.from_bytes(x[i::4],'little') for i in range(4)]
  print(idx,peak,round(total/48000,1),t1,t2,flush=True)
  assert (not t1 or t1<36000) and 36000<t2<48000
if __name__=='__main__':
 print('index, worst simulated kernel delta, mean, first valid tick, second complete tick',flush=True)
 for i in (0,184,232,311):profile(i)
