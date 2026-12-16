/* T5.2: wrap the existing four-frame mixer call. No transport changes.
 * One pass costs 4 samples at 48 kHz. Two consecutive late returns
 * disarm the auxiliary graph until its source has been released.
 * Do not change the caller's CYCLES enable setting. */
.text
    JUMP.L start;
    JUMP.L finish;
start:
    P1.L=0x9014; P1.H=0xcc;
    R1=[P1];
    CC=BITTST(R1,1);
    IF !CC JUMP original_start;
    P1.L=0x9100; P1.H=0xcc;
    R1=SYSCFG;
    [P1+56]=R1;
    BITSET(R1,1);
    SYSCFG=R1;
    R1=1;
    [P1+52]=R1;
    R1=CYCLES;
    [P1+60]=R1;
original_start:
    .short 0xdead,1
finish:
    P1.L=0x9100; P1.H=0xcc;
    R1=[P1+52];
    CC=R1==0;
    IF !CC JUMP measured;
    .short 0xdead,3
measured:
    LINK 12;
    .short 0xdead,2
    R2=CYCLES;
    P1.L=0x9100; P1.H=0xcc;
    R1=[P1+60];
    R2=R2-R1;
    R1=[P1+56];
    SYSCFG=R1;
    R1=0;
    [P1+52]=R1;
    /* +38 tripped, +39 consecutive, +40 peak, +44 trips, +48 last */
    R1=[P1+40];
    CC=R1<R2 (IU);
    IF CC R1=R2;
    [P1+40]=R1;
    [P1+48]=R2;
    R1=43008 (Z);
    CC=R2<R1 (IU);
    R1=0;
    IF CC JUMP reset;
    R1=B[P1+39] (Z);
    R1+=1;
    CC=R1==1;
    IF CC JUMP reset;
    R1=1;
    B[P1+38]=R1;
    R1=[P1+44]; R1+=1;
    [P1+44]=R1;
    P2.L=0x9014; P2.H=0xcc;
    R1=0;
    [P2]=R1;
    SSYNC;
reset:
    B[P1+39]=R1;
    /* T4 owns the four audio words only during its fixed 52->75 mode.
       The dynamic path and that mode exclude one another. */
    P2.L=0x9100; P2.H=0xe7;
    R1=[P2+4]; CC=R1==0;
    IF !CC JUMP done;
    R1=[P2+12]; CC=R1==0;
    IF !CC JUMP done;
    R1=W[P1+8] (Z);
    R1.H=0x5232;
    [P2+16]=R1;
    R1=[P1+40]; [P2+20]=R1;
    R1=[P1+44]; [P2+24]=R1;
    [P2+28]=R2;
done:
    UNLINK;
    RTS;
.balign 4
