.text
/* BF527 positive spectral flux kernel. One call per four 48k frames.
   P5 context. 0 phase, 4 PCM cursor, 8 FFT stride, 12 FFT cursor,
   16 butterfly distance, 20 twiddle cursor, 24 previous magnitude cursor,
   28/32 low/high increment, 36 twiddles, 40 window, 44 rev,
   48 complex array base, 52 previous base, 56/60 temp cursors.
   Caller supplies contiguous 256 s16 window at phase zero, oldest first.
   All addresses for tables / workspace supplied at runtime. */
flux:
 R0=[P5]; R1=R0; R1+=1; [P5]=R1;
 R2=8; CC=R0<R2; IF CC JUMP window;
 R2=40 (X); CC=R0<R2; IF CC JUMP butterflies;
 R2=45 (X); CC=R0<R2; IF CC JUMP magnitude;
 R2=59 (X); CC=R0==R2; IF !CC JUMP idle;
 R0=0; [P5]=R0;
idle:
 RTS;
window:
 CC=R0==0; IF !CC JUMP resume;
 P0=[P5+40]; P1=[P5+44];
 P2=[P5+48]; [P5+12]=P2;
 P3=[P5+36]; [P5+20]=P3;
 P3=[P5+52]; P3+=2; [P5+24]=P3;
 R3=4; [P5+16]=R3;
 R3=512 (X); [P5+8]=R3;
 R3=0; [P5+28]=R3; [P5+32]=R3;
 JUMP startw;
resume:
 P0=[P5+56]; P1=[P5+60]; P2=[P5+48];
startw:
 P3=[P5+4]; R7=32 (X); P4=R7; LSETUP(winloop,winend) LC0=P4;
winloop:
 R1=W[P3++] (X); R2=W[P0++] (X); R1*=R2;
 R3=W[P1++] (Z); P4=R3; P4=P4+P2;
 R1<<=1; R1>>=16;
winend: [P4]=R1;
 [P5+4]=P3; [P5+56]=P0; [P5+60]=P1;
 RTS;
butterflies:
 P0=[P5+12]; P1=[P5+16]; P1=P1+P0;
 P3=[P5+20]; P4=[P5+8];
 R1=512 (X); P2=R1; R2=[P5+36]; R1=R1+R2; P2=R1;
 R7=32 (X); LC0=R7;
 LSETUP(butterfly,advance) LC0;
butterfly:
 /* Q15 packed complex values. Dual MAC and dual add/sub halve both lanes. */
 R0=[P1]; R1=[P3];
 A1=R0.H*R1.L, A0=R0.L*R1.L (IS) || R6=[P0];
 A1-=R0.L*R1.H, A0+=R0.H*R1.H (IS);
 R4=A0.W; R5=A1.W; R4>>>=15; R5>>>=15;
 R1=PACK(R5.L,R4.L);
 R2=R6+|+R1, R3=R6-|-R1 (ASR);
 [P0++]=R2; [P1++]=R3;
 P3=P3+P4; CC=P3==P2; IF !CC JUMP advance;
 P3=[P5+36]; P0=P1; P1=[P5+16]; P1=P1+P0;
advance: NOP;
 [P5+20]=P3; [P5+12]=P0;
 R1=[P5]; R1<<=30; CC=R1==0; IF !CC JUMP done;
 R0=[P5+8]; R0>>=1; [P5+8]=R0;
 R0=[P5+16]; R0<<=1; [P5+16]=R0;
 P0=[P5+48]; P0+=4; [P5+56]=P0;
 P0=[P5+48]; [P5+12]=P0;
done:
 RTS;
magnitude:
 P0=[P5+56]; P1=[P5+24];
 P2=P5; P2+=32;
 R7=32 (X); R1=44 (X); CC=R0==R1; IF !CC JUMP low;
 R7=27;
low:
 R1=40 (X); CC=R0==R1; IF !CC JUMP band;
 R7=4; P2+=-4;
band:
 R6=[P2]; R5=0; P3=R7; LSETUP(magloop,magend) LC0=P3;
magloop:
 R0=W[P0++] (X); R1=W[P0++] (X); R0=ABS R0; R1=ABS R1;
 R2=MAX(R0,R1); R3=MIN(R0,R1); R3>>=1; R2=R2+R3;
 R3=W[P1] (Z); W[P1++]=R2; R4=R2>>2; R2=R2-R3; CC=R2<R4; IF CC R2=R5; 
magend: R6=R6+R2;
 [P2]=R6; [P5+56]=P0; [P5+24]=P1;
 RTS;
