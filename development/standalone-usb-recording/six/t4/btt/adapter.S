.text
/* Incoming standalone B6 78 NN. R0 holds unsigned NN. Preserve the precise
   T3 phase path (0 and 0x51). Only 0x52..0x7d belong to this module. */
uart:
 R3=0x7e (X);
 CC=R0<R3; IF !CC JUMP extra;
 R3=0x52 (X);
 CC=R0<R3; IF CC JUMP other;
 @CTRL_P1@
 R3=0x56 (X);
 CC=R0<R3; IF CC JUMP begin;
 CC=R0==R3; IF CC JUMP halt_session;
 /* 0x58..0x7d = 60..208 BPM in 4 BPM steps. One-shot. */
 R3=0x49 (X); R1=R0-R3;
 R3=400 (X); R1*=R3; [P1+52]=R1;
 RTS;
halt_session:
 R0=0;
 R1=0; [P1+52]=R1;
 JUMP save;
begin:
 R1=0; [P1+32]=R1;
save:
 @GATE_P1@
 [P1]=R0; RTS;
extra:
 .short 0xdead,0x1401
other:
 R3=0x51 (X);
 .short 0xdead,0x1402
.org 0x60
meter:
 [--SP]=P4;
 @GATE_P4@
 R2=[P4]; CC=R2==0; IF CC JUMP idle_meter;
 @CTRL_P4@
 CC=P3==0; IF !CC JUMP packet;
 [--SP]=(R7:0,P5:0); [--SP]=RETS;
 [--SP]=A0.W; [--SP]=A0.X; [--SP]=A1.W; [--SP]=A1.X;
 [--SP]=LC0; [--SP]=LT0; [--SP]=LB0;
 @CTX_P5@
 R7=R2;
 R1=[P4+32]; CC=R1==0; IF !CC JUMP selected;
 /* First fft frame is completely reloaded and its flux is ignored.
    No previous magnitude/history is consumed by the second frame. */
 [P4+4]=R1; [P4+8]=R1; [P4+12]=R1; [P4+24]=R1; [P4+28]=R1;
 [P5]=R1; [P4+40]=R1;
 P3=P4; P3+=32; P3+=32;
 R0=[P4+52]; [P3+16]=R0; [P4+52]=R1;
 @INIT@
selected:
 R1+=1; [P4+32]=R1;
 /* Select in the same sample bank as the stock gain reconstruction.
    52 RCA A = P1+4, 53 RCA B = P2+4, 54 USB A = P2, 55 USB B = P1. */
 P0=P1; CC=BITTST(R7,0); IF CC P0=P2;
 CC=BITTST(R7,2); IF CC JUMP digital;
 P0+=4; JUMP average;
digital:
 P0=P2; CC=BITTST(R7,0); IF CC P0=P1;
average:
 R2=0; R3=0;
 .rept 4
 R0=[P0]; R1=[P0+8]; R0>>>=16; R1>>>=16;
 R2=R2+R0; R3=R3+R1; P0+=16;
 .endr
 R0=ABS R2; R1=ABS R3; CC=R0<R1; IF CC R2=R3;
 R0=R2>>>2;
 CALL stream;
 @CTRL_P4@
 R3=0;
 R1=[P4+32]; R2=35315 (Z); CC=R1<R2; IF CC JUMP ready_byte;
 R2=47315 (Z); CC=R1<R2; IF CC JUMP before_final;
 R2+=32; CC=R1<R2; IF CC JUMP transmit;
 /* End the request if the panel never sends a release. */
 @GATE_P0@
 [P0]=R3; JUMP ready_byte;
before_final:
 R2=35347 (Z); CC=R1<R2; IF !CC JUMP ready_byte;
transmit:
 R2=[P4+28]; CC=R2==0; IF CC JUMP ready_byte;
 /* Serial reply. One byte in low 4+4 bits, repeated in each of four frames.
    Ticks repeat big-endian result and result xor A55A. The signed payload
    cannot itself be a tempo in the allowed range. Only 32 ticks per score. */
 R0=0xa55a (Z); R0=R2^R0;
 R2<<=16; R2=R2|R0;
 R1+=1; R0=3; R1=R1&R0; R1<<=3;
 R2=LSHIFT R2 BY R1.L; R2>>=24;
 R3=256 (X); R3=R3|R2;
ready_byte:
 [P4+40]=R3;
 LB0=[SP++]; LT0=[SP++]; LC0=[SP++];
 A1.X=[SP++]; A1.W=[SP++]; A0.X=[SP++]; A0.W=[SP++];
 RETS=[SP++]; (R7:0,P5:0)=[SP++];
packet:
 R2=[P4+40]; P4=[SP++];
 R1=[P2+4]; R0=[P2+12];
 CC=R2==0; IF CC JUMP feed;
 R3=-3841 (X); R1=R1&R3; R0=R0&R3;
 R3=R2<<24; R3>>=28; R3<<=8; R1=R1|R3;
 R2<<=28; R2>>=20; R0=R0|R2;
feed:
 [P0]=R1; [P0+8]=R0; RTS;
idle_meter:
 P4=[SP++];
 .short 0xdead,0x1403
copy:
 R1=[P2+4]; R0=[P2+12]; JUMP feed;
