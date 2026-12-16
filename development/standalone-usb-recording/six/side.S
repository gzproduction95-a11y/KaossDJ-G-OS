.text
/* Runtime overlay for T2 R9 diagnostic slot. All entry points are called
   only by Standalone except for the shared Cue sum (disabled on idle).
   Keep the T2 gain history, calibration, session checks and dry fallback. */
start:
    P0.L=0xf300; P0.H=0xe7;
    P1=P0; P1+=8; [P0]=P1;
    R1=0;
    .rept 8
    [P1++]=R1;
    .endr
    .short 0xdead,1
.org 0x24
selector:
    P1=[SP++];
    R4=-256;
    CC=BITTST(R0,0);
    IF !CC JUMP analog;
    CC=BITTST(R0,3);
    IF CC JUMP analog;
    [--SP]=(R7:4,P5:3);
    [--SP]=R2; [--SP]=R3;
    R7=P0; R6=P3;
    R7=R7-R6; P4=R7;
    R6=[P4]; R6>>=8;
    R7=3;
    R5=4;
next:
    R1=[P4]; R1>>=8;
    R4=R1^R6; R4=R4&R7;
    CC=R4==0; IF !CC JUMP reject;
    R4=[P4+8]; R4>>=8;
    R4=R4^R1; R4=R4&R7;
    CC=R4==0; IF CC JUMP reject;
    R6+=1; P4+=16;
    R5+=-1; CC=R5==0; IF !CC JUMP next;
    R1=[P0]; R2=[P0+8]; R4=R1^R2;
    R4>>=8; R4=R4&R7;
    CC=R4==R7; IF CC JUMP four;
    /* One six-channel frame. A carries 6 high cue bits per side.
       B carries the remaining 8. R tag XOR L is 1 for line, 2 for USB. */
    P4.L=0xf308; P4.H=0xe7;
    R6=P3; R6>>=1; P5=R6; P4=P4+P5;
    R5=[P1]; R6=[P1+8];
    R3=R1<<16; R3>>=26; R3<<=26;
    R5<<=16; R5>>=24; R5<<=18; R3=R3|R5;
    [P4++]=R3;
    R3=R2<<16; R3>>=26; R3<<=26;
    R6<<=16; R6>>=24; R6<<=18; R3=R3|R6;
    [P4]=R3;
    R3=-1; R3<<=16;
    R2=R2&R3;
    CC=R4==1; IF CC JUMP line;
    R1=R1&R3;
    SP+=8;
    (R7:4,P5:3)=[SP++];
    R4=-1; R4<<=16;
    RTS;
line:
    R1>>>=16; [P2+20]=R1;
    R3=[SP++]; R2=[SP++];
    (R7:4,P5:3)=[SP++];
    R4=-1; R4<<=16;
    .short 0xdead,2
four:
    SP+=8; (R7:4,P5:3)=[SP++];
    R0=-1024 (X); R1=R1&R0; R2=R2&R0;
    RTS;
reject:
    R3=[SP++]; R2=[SP++];
    (R7:4,P5:3)=[SP++];
analog:
    CC=BITTST(R0,1); IF !CC JUMP dry;
    .short 0xdead,3
dry:
    .short 0xdead,4
.org 0x110
cue:
    P0.L=0xf300; P0.H=0xe7;
    P1=[P0]; CC=P1==0; IF CC JUMP skip;
    R0=[P1++]; R4=R4+R0 (S);
    R0=[P1++]; R5=R5+R0 (S);
    [P0]=P1;
    P1.L=0xf328; P1.H=0xe7;
    R0=[P0]; R1=P1; CC=R0==R1; IF !CC JUMP skip;
    R0=0; [P0]=R0;
skip:
    .short 0xc810,0x8614,0x901b,0x9c04,0xc011,0x8e1c
    P0.L=0x4fee; P0.H=0xffa0; JUMP(P0);
.org 0x158
/* The two analog inputs are still distinct here. Only while asked, copy
   eight bits of A magnitude in two nibbles of the B monitor stream. */
meter:
    R1=[P2+4]; R0=[P2+12];
    P2.L=0xf32c; P2.H=0xe7;
    R2=[P2];
    CC=R2==0;
    IF CC JUMP feed;
    R2=[P1+4]; R3=[P1+12];
    R2=ABS R2; R3=ABS R3;
    R2=MAX(R2,R3);
    R2>>=23;
    R3=-1; R3<<=12;
    R1=R1&R3; R0=R0&R3;
    R3=R2>>4; R3<<=8; R1=R1|R3;
    R2<<=28; R2>>=20; R0=R0|R2;
feed:
    [P0]=R1; [P0+8]=R0;
    P2=[P5]; P2=P2+P3;
    RTS;
switch:
    R3=0x52 (X); CC=R0==R3; R1=CC;
    IF CC JUMP set;
    R3+=1; CC=R0==R3;
    IF !CC JUMP other;
set:
    P1.L=0xf32c; P1.H=0xe7; [P1]=R1; RTS;
other:
    R3=0x51 (X);
    .short 0xdead,5
