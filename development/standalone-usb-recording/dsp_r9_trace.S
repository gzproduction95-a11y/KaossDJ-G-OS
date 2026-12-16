/* E7F100. One synchronized snapshot per authorized Standalone USB session.
   The factory mixer runs first. The capture never writes to the audio banks.
   E7F300 points at 4 state words followed by 88 fixed observations. */
.text
.Lbase:
    JUMP.S .Laudio;
    JUMP.S .Lreport;

.Laudio:
    [--SP] = RETS;
    SP += -12;
    P1.L = 0xe63e;
    P1.H = 0xe9;
    CALL (P1);
    SP += 12;
    P0.L = 0xe918;
    P0.H = 0xe9;
    P0 = [P0];
    CC = P0 == 0;
    IF CC JUMP .Lend;
    R1 = [P0+16];             /* Zero after the dry path is restored. */
    CC = R1 == 0;
    IF CC JUMP .Lend;

    P1.L = 0xf300;
    P1.H = 0xe7;
    R2 = [P1+4];
    R3 = [P1];
    CC = R1 == R3;
    IF CC JUMP .Lcount;
    R2 = 0;
    [P1+4] = R2;
    [P1+8] = R2;
    [P1] = R1;
.Lcount:
    R3 = 513 (Z);
    CC = R2 < R3 (IU);
    IF !CC JUMP .Lend;
    R2 += 1;
    CC = R2 == R3;
    IF !CC JUMP .Lpublish;

    /* R7 is the original callback's callee-saved audio object. */
    [--SP] = R2;
    P0 = R7;
    P2 = P1;
    P2 += 16;
    [--SP] = P1;
    P1 = [P0];               /* SPORT0 RX, 4 frames / 16 native words. */
    CALL .Lcopy16;
    P1 = [P0+4];             /* SPORT1 RX. */
    CALL .Lcopy16;
    P1.L = 0x0040;
    P1.H = 0xff90;           /* Consecutive 4-frame buffers before and after Master. */
    CALL .Lcopy16;

    P1 = [P0+12];            /* SPORT1 TX. The +0/+8 lanes feed the main MCU. */
    R0 = 4;
.Lforwarded:
    R1 = [P1];
    [P2++] = R1;
    R1 = [P1+8];
    [P2++] = R1;
    P1 += 16;
    R0 += -1;
    CC = R0 == 0;
    IF !CC JUMP .Lforwarded;
    /* Deck working buffers: 4 stereo frames each before final route selection. */
    P1.L = 0x3464;
    P1.H = 0xff90;
    CALL .Lcopy16;

    /* Fixed mixer and handshake state, sampled in the same callback. */
    P1.L = 0x3c0c;
    P1.H = 0xff80;
    R1 = [P1];
    [P2++] = R1;
    P1.L = 0x3bec;
    R1 = [P1];
    [P2++] = R1;
    P1.L = 0x3b74;
    R1 = [P1];
    [P2++] = R1;
    P1.L = 0x3b2c;
    R1 = [P1++];
    [P2++] = R1;
    R1 = [P1];
    [P2++] = R1;
    P0.L = 0xe918;
    P0.H = 0xe9;
    P0 = [P0];
    R1 = [P0+12];
    [P2++] = R1;
    R1 = [P0+20];
    [P2++] = R1;
    R1 = [P0+8];
    R2 = [P0+4];
    R1 = R1 - R2;
    R1 >>= 3;
    [P2++] = R1;
    R1 = [P0+24];
    [P2++] = R1;
    R1 = [P0+28];
    [P2++] = R1;
    R1 = [P0+44];
    [P2++] = R1;
    R1 = [P0+48];
    [P2++] = R1;

    /* First frame of the alternate pair for each deck's mixer route. */
    P1.L = 0x34a4;
    P1.H = 0xff90;
    R1 = [P1++];
    [P2++] = R1;
    R1 = [P1];
    [P2++] = R1;
    R1 = [P1+28];
    [P2++] = R1;
    R1 = [P1+32];
    [P2] = R1;

    P1 = [SP++];
    R2 = [SP++];
    SSYNC;
.Lpublish:
    [P1+4] = R2;
.Lend:
    RETS = [SP++];
    RTS;

.Lcopy16:
    R0 = 16 (Z);
.Lcopy:
    R1 = [P1++];
    [P2++] = R1;
    R0 += -1;
    CC = R0 == 0;
    IF !CC JUMP .Lcopy;
    RTS;

.Lreport:
    /* R3 is the unmodified ready/active/stop ACK. Send one trace word on
       alternate polls, leaving stop acknowledgements untouched. */
    R0 = [P0+20];
    R1 = 10 (Z);
    CC = R3 < R1 (IU);
    IF !CC JUMP .Lreply;
    P1 = P0;
    P1.L = 0xf300;
    R1 = [P1];
    CC = R1 == R0;
    IF !CC JUMP .Lreply;
    R1 = [P1+4];
    R2 = 513 (Z);
    CC = R1 == R2;
    IF !CC JUMP .Lreply;
    R1 = [P1+8];
    R2 = R1 >> 1;
    BITTGL(R1,0);
    CC = BITTST(R1,0);
    IF CC JUMP .Lsave;
    R3 = 31 (Z);
    CC = R2 < R3 (IU);
    R3 = 33 (Z);
    IF CC JUMP .Lindex;
    R3 += 6;
.Lindex:
    R3 = R3 + R2;
    CC = R2 == 0;
    IF CC JUMP .Ladvance;
    R2 <<= 2;
    R0 = P1;
    R0 = R0 + R2;
    P2 = R0;
    R0 = [P2+12];
.Ladvance:
    R1 += 2;
    R2 = 178 (Z);
    CC = R1 == R2;
    R2 = 0;
    IF CC R1 = R2;
.Lsave:
    [P1+8] = R1;
.Lreply:
    .short 0x2000 | (((0xe7fd5a-0xe7f100-(.-.Lbase))/2)&0xfff)
