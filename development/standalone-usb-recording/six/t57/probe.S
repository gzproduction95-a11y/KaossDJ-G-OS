/* An explicit request freezes a single 4-sample block, with no writes
   to the transport samples. Use ordinary status replies between parts.
   0xe7aa00 request counter / pending blocks / last timing / peak timing
   +16 seed / +20 packet ordinal / +24 retry count / +28 SYSCFG
   +32 snapshot.  The host reads only fixed, named pages. */
.text
base:
 JUMP.S command;
 JUMP.S begin;
 JUMP.S mixer;
 JUMP.S report;
command:
 R1=127 (X); CC=R0==R1; IF !CC JUMP ignore;
sample:
 P1.L=0xaa00; P1.H=0xe7;
 R1=[P1+4]; CC=R1==0; IF !CC JUMP ignore;
 R1=0; [P1+16]=R1; [P1+20]=R1; [P1+12]=R1;
 R1=3; [P1+24]=R1;
 R1=[P1]; R1+=1; [P1]=R1;
 R1=129 (X); [P1+4]=R1;
ignore:
 RTS;
begin:
 P1.L=0xaa00; P1.H=0xe7;
 R1=[P1+4]; CC=R1==0; IF CC JUMP normal;
 R2=129 (X); CC=R1==R2; IF !CC JUMP clock;
 R1+=-1; [P1+4]=R1;
clock:
 R1=SYSCFG; [P1+28]=R1; BITSET(R1,1); SYSCFG=R1;
 R1=CYCLES; [P1+8]=R1;
normal:
 .short 0xdead,1
mixer:
 [--SP]=RETS; SP+=-12;
 .short 0xdead,2
 SP+=12;
 P1.L=0xaa00; P1.H=0xe7;
 R1=[P1+4]; CC=R1==0; IF CC JUMP done;
 R2=129 (X); CC=R1==R2; IF CC JUMP done;
 R0=CYCLES; R2=[P1+8]; R0=R0-R2;
 R2=[P1+28]; SYSCFG=R2;
 R2=[P1+12]; CC=R2<R0 (IU); IF CC R2=R0; [P1+12]=R2;
 R1+=-1; [P1+4]=R1; CC=R1==0; IF !CC JUMP done;
 P0.L=0xe918; P0.H=0xe9; P0=[P0]; CC=P0==0; IF CC JUMP done;
 R0=[P0+16]; CC=R0==0; IF CC JUMP done;
 [--SP]=P1; [--SP]=R0;
 P2=P1; P2+=32;
 /* 1 generation and 2 observed maximum, then first two raw frames each. */
 R1=[P1]; [P2++]=R1; R1=[P1+12]; [P2++]=R1;
 P0=R7;
 P1=[P0]; CALL copy8;
 P1=[P0+4]; CALL copy8;
 /* 19..34 pre- and post-Master. 35..42 actual digital return. */
 P1.L=0x0040; P1.H=0xff90; CALL copy16;
 P1=[P0+12]; R0=4;
chan:
 R1=[P1]; [P2++]=R1; R1=[P1+8]; [P2++]=R1;
 P1+=16; R0+=-1; CC=R0==0; IF !CC JUMP chan;
 /* 43..58 working decks, 59..66 headphone TX, 67..74 live single FX controller. */
 P1.L=0x3464; P1.H=0xff90; CALL copy16;
 P1=[P0+12]; R0=4;
phones:
 R1=[P1+4]; [P2++]=R1; R1=[P1+12]; [P2++]=R1;
 P1+=16; R0+=-1; CC=R0==0; IF !CC JUMP phones;
 P1.L=0x9100; P1.H=0xcc; CALL copy8;
 /* 75..82 tempo stream, 83..86 backend, 87 master, 88 route. */
 P1.L=0xbb40; P1.H=0xe7; CALL copy8;
 P1.L=0xbb80; P1.H=0xe7;
 R1=[P1+16]; [P2++]=R1; R1=[P1+28]; [P2++]=R1;
 R1=[P1+36]; [P2++]=R1; R1=[P1+40]; [P2++]=R1;
 P1.L=0x3c0c; P1.H=0xff80; R1=[P1]; [P2++]=R1;
 P1.L=0x3bec; R1=[P1]; [P2]=R1;
 R0=[SP++]; P1=[SP++]; SSYNC; [P1+16]=R0;
done:
 RETS=[SP++]; RTS;
copy16:
 R0=16; JUMP.S copy;
copy8:
 R0=8;
copy:
 R1=[P1++]; [P2++]=R1;
 R0+=-1; CC=R0==0; IF !CC JUMP copy;
 RTS;
report:
 /* Preserve handshake and stop. Emit only in an established session. */
 R0=[P0+20]; CC=R3==3; IF CC JUMP stream; R1=7; CC=R3==R1; IF !CC JUMP reply;
stream:
 P1.L=0xaa00; P1.H=0xe7;
 R1=[P1+16]; CC=R1==0; IF CC JUMP reply;
 CC=R0==R1; IF !CC JUMP clear;
 R1=[P1+20]; R2=R1>>1; R1+=1; [P1+20]=R1;
 CC=BITTST(R1,0); IF CC JUMP reply;
 R3=31; CC=R2<R3 (IU); R3=33 (X); IF CC JUMP index;
 R3+=6;
index:
 R3=R3+R2;
 CC=R2==0; IF CC JUMP reply;
 R2<<=2; P2=R2; P2=P1+P2; R0=[P2+28];
 R2=178 (X); CC=R1==R2; IF !CC JUMP reply;
 R1=0; [P1+20]=R1;
 R1=[P1+24]; R1+=-1; [P1+24]=R1;
 CC=R1==0; IF !CC JUMP reply;
clear:
 R1=0; [P1+16]=R1;
reply:
 .short 0xdead,3
.balign 4
