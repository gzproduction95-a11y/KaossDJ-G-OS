.text
/* BF527 tempo-only backend. Context P5, word offsets in bytes:
   0 raw clipped strength (halfword per bin, first zero), 4 n, 8 ac scratch,
   12 centered scratch, 16 recent Tap in hundredths or zero, 20 step,
   24 lag, 28 score, 32 floor, 36 reject, 40 result (0=no update).
   Call once per audio block, 861 calls. 570 or 770 bins. Clobbers LC0. */
score:
 R0=[P5+20]; R1=R0; R1+=1; [P5+20]=R1;
 /* 7 sum chunks, 1 tail check, 7 center chunks, lag and score passes.
    Split division work over the final four ticks to bound the worst block. */
 R1=7; CC=R0<R1; IF CC JUMP sum_chunk;
 CC=R0==R1; IF CC JUMP tail_check;
 R1=15; CC=R0<R1; IF CC JUMP center;
 R1=740 (X); CC=R0<R1; IF CC JUMP lag;
 R2=857 (X); CC=R0<R2; IF CC JUMP candidate;
 JUMP refine;
sum_chunk:
 R5=[P5+52]; R6=[P5+56]; CC=R0==0; IF !CC JUMP accumulate;
 R5=0; R6=0; [P5+24]=R6; [P5+28]=R6; [P5+36]=R6; [P5+40]=R6;
accumulate:
 R2=R0<<7; R3=[P5+4]; R1=R3-R2; CC=R1<=0; IF CC JUMP sum_end;
 R4=128 (X); R1=MIN(R1,R4); P2=R1;
 R2<<=1; P0=[P5]; P1=R2; P0=P0+P1;
 LSETUP(sum1,sum2) LC0=P2;
sum1: R1=W[P0++] (Z);
 R5=MAX(R5,R1);
sum2: R6=R6+R1;
 [P5+52]=R5; [P5+56]=R6;
sum_end:
 R1=6; CC=R0==R1; IF !CC JUMP end_chunk;
 [--SP]=RETS; R0=R6; R1=R3; CALL divide; [P5+32]=R0; RETS=[SP++];
end_chunk:
 RTS;
tail_check:
 R5=[P5+52]; R0=[P5+32];
 R2=[P5+4]; R3=200 (X); R2=R2-R3; R2<<=1; P1=R2; P0=[P5]; P0=P0+P1; R6=0; P2=R3;
 LSETUP(tail1,tail2) LC0=P2;
tail1: R1=W[P0++] (Z);
tail2: R6=MAX(R6,R1);
 R6<<=2; CC=R6<R5; IF CC JUMP reject_tail;
 R1=20; R0<<=2; R0=MAX(R1,R0);
 CC=R5<R0; R0=CC; [P5+36]=R0;
 RTS;
reject_tail:
 R0=1; [P5+36]=R0; RTS;
center:
 R0+=-8; R0<<=7; R2=[P5+4]; R2=R2-R0;
 CC=R2<=0; IF CC JUMP end_chunk;
 R1=128 (X); R1=MIN(R1,R2); P2=R1; R0<<=1; P3=R0;
 P0=[P5]; P1=[P5+12]; P0=P0+P3; P1=P1+P3;
 R2=[P5+32]; R3=0;
 LSETUP(center1,center2) LC0=P2;
center1: R1=W[P0++] (Z);
 R1=R1-R2; R1=MAX(R1,R3);
center2: W[P1++]=R1;
 RTS;
lag:
 R0+=-15; R1=R0<<2; P3=R1; P4=[P5+8]; P4=P4+P3;
 R2=0; CC=R0==0; IF CC JUMP use_lag;
 R1=56 (X); CC=R0<R1; IF CC JUMP storelag;
 R1=710 (X); CC=R1<R0; IF CC JUMP storelag;
use_lag:
 R1=[P5+4]; R1=R1-R0; CC=R1<=0; IF CC JUMP storelag;
 R0<<=1; P3=R0; P0=[P5+12]; P1=P0+P3;
 [--SP]=I0; [--SP]=L0; L0=R2; I0=P1;
 R1+=-1; P2=R1;
 A0=0; R0=W[P0++] (Z); R1.L=W[I0++];
 CC=P2==0; IF CC JUMP last;
 LSETUP(dot,dot) LC0=P2;
dot: A0+=R0.L*R1.L (IS) || R0=W[P0++] (Z) || R1.L=W[I0++];
last:
 A0+=R0.L*R1.L (IS);
 R2=A0.W; R2>>=6;
 L0=[SP++]; I0=[SP++];
storelag:
 [P4]=R2; RTS;
candidate:
 R7=R0-R1; R7+=60;
 R6=R7<<2; R5=0; R4=0; P0=[P5+8];
harmonic:
 P1=R6; P1=P0+P1;
 R0=[P1+-4]; R1=[P1]; R2=[P1+4];
 R1<<=1; R0=R0+R1; R0=R0+R2;
 R3=-R4; R0=LSHIFT R0 BY R3.L; R5=R5+R0;
 R6<<=1; R4+=1; CC=R4==3; IF !CC JUMP harmonic;
 R0=[P5+16]; CC=R0==0; IF CC JUMP prior;
 R0*=R7; R1.L=0x4f80; R1.H=0x12;
 R0=R0-R1; R0=ABS R0;
 R1.L=0xa5e0; R1.H=1;
 CC=R0<R1; IF !CC JUMP compare;
 R5<<=1; JUMP compare;
prior:
 R0=R7; R0+=-60; R1=R0<<1; R0=R0+R1;
 R2=176 (X); R2=R2-R7; R2<<=1;
 R1=48 (X); R0=MIN(R0,R1); R0=MIN(R0,R2);
 R1=R5>>8; R0*=R1; R5=R5+R0;
compare:
 R0=[P5+28]; CC=R0<R5; IF !CC JUMP skip;
 [P5+28]=R5; [P5+24]=R7;
skip:
 RTS;
refine:
 R7=R0-R2;
 R0=[P5+36]; CC=R0==0; IF !CC JUMP skip;
 P0=[P5+8]; R0=[P0]; CC=R0==0; IF CC JUMP skip;
 R1=[P5+28]; CC=R1<R0; IF CC JUMP skip;
 [--SP]=RETS;
 CC=R7==3; IF CC JUMP finish_score;
 CC=R7==0; IF !CC JUMP advance_power;
 R0=0; [P5+44]=R0; [P5+48]=R0;
advance_power:
 R0=1; R7=LSHIFT R0 BY R7.L;
multiple:
 R5=[P5+24]; R5*=R7; R6=R5-R7; R3=R5+R7;
 R1=R5<<2; P1=R1; P1=P0+P1; R4=[P1];
 R1=R6<<2; P1=R1; P1=P0+P1;
locate:
 R1=[P1++]; CC=R4<R1; IF CC R5=R6; IF CC R4=R1;
 R6+=1; CC=R6<=R3; IF CC JUMP locate;
 R1=10; R1*=R4; R2=[P0]; CC=R1<R2; IF CC JUMP further;
 R1=R5<<2; P1=R1; P1=P0+P1;
 R2=[P1+-4]; R3=[P1+4]; R1=R4<<1; R1=R1-R2; R1=R1-R3;
 R0=0; CC=R1<=0; IF CC JUMP precision;
 R6=R3-R2; R0=ABS R6; R0<<=5;
 CALL divide;
 R1=32 (X); CC=R1<R0; IF CC JUMP further;
 R1=-R0; CC=R6<0; IF CC R0=R1;
precision:
 R5<<=6; R5=R5+R0; R5*=R7;
 R0=[P5+44]; R0=R0+R5; [P5+44]=R0;
 R1=R7; R1*=R7; R0=[P5+48]; R0=R0+R1; [P5+48]=R0;
further:
 JUMP exit_score;
finish_score:
 R1=[P5+44]; CC=R1==0; IF CC JUMP exit_score;
 R0.L=0xe000; R0.H=0x493; R2=[P5+48]; R0*=R2; R2=R1>>1; R0=R0+R2;
 CALL divide; [P5+40]=R0;
exit_score:
 RETS=[SP++]; RTS;
/* Positive integer R0 / R1, safe here for numerator < 2^31. */
divide:
 R2=0; R3=0; R4=31; R0<<=1;
divloop:
 R2<<=1; R3<<=1; CC=R0<0; IF !CC JUMP no_bit;
 R2+=1;
no_bit:
 R0<<=1; CC=R2<R1; IF CC JUMP no_sub;
 R2=R2-R1; R3+=1;
no_sub:
 R4+=-1; CC=R4==0; IF !CC JUMP divloop;
 R0=R3; RTS;
