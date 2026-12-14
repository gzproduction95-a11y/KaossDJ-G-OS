/* Development decoder for fixed but unknown 4-frame alignment.
   R0 points at 4 native SPORT frames with the return in +0/+8.
   R1 points at 7 words owned by the audio callback:
   recent gain, rolling token, valid length, locked phase, last token,
   accepted gain, authorized seed. Clear the state and set seed before use.
   R0 returns the accepted token, or zero. This routine is not in R6. */
.text
.global dsp_marker_framer
dsp_marker_framer:
    [--SP] = (R7:4);
    P0 = R0;
    P1 = R1;
    R6 = 0;
    R7 = 4;
.Lnext:
    R0 = [P0];
    R1 = [P0+8];
    P0 += 16;
    R0 >>>= 8;
    R2 = R0.L (X);
    CC = R0 == R2;
    IF !CC JUMP .Linvalid;
    R2 = R1 >> 24;
    R1 >>= 8;
    R3 = R2 << 8;
    R3 = R3 | R2;
    R1 = R1 ^ R3;
    R3 = 255 (Z);
    R1 = R1 ^ R3;
    R1 = R1.L (X);
    CC = R0 == R1;
    IF !CC JUMP .Linvalid;

    R1 = [P1];
    R3 = [P1+8];
    R4 = 0;
    CC = R0 == R1;
    IF !CC R3 = R4;
    [P1] = R0;
    R1 = [P1+4];
    R1 <<= 8;
    R1 = R1 | R2;
    [P1+4] = R1;
    R2 = 4;
    CC = R3 < R2 (IU);
    IF !CC JUMP .Lcandidate;
    R3 += 1;
    [P1+8] = R3;
    CC = R3 == R2;
    IF !CC JUMP .Lcontinue;

.Lcandidate:
    CC = R1 == 0;
    IF CC JUMP .Lcontinue;
    R4 = -1;
    CC = R1 == R4;
    IF CC JUMP .Lcontinue;
    R3 = [P1+12];
    CC = R3 == 0;
    IF CC JUMP .Lseed;
    CC = R3 == R7;
    IF !CC JUMP .Lcontinue;
    R3 = [P1+16];
    CC = R1 <= R3 (IU);
    IF CC JUMP .Lcontinue;
    R3 = R1 - R3;
    R4 = 64 (Z);
    CC = R4 < R3 (IU);
    IF CC JUMP .Lcontinue;
    JUMP .Laccept;
.Lseed:
    R3 = [P1+24];
    CC = R1 == R3;
    IF !CC JUMP .Lcontinue;
    [P1+12] = R7;
.Laccept:
    [P1+16] = R1;
    [P1+20] = R0;
    R6 = R1;
    JUMP .Lcontinue;
.Linvalid:
    R2 = 0;
    [P1+8] = R2;
.Lcontinue:
    R7 += -1;
    CC = R7 == 0;
    IF !CC JUMP .Lnext;
    R0 = R6;
    (R7:4) = [SP++];
    RTS;
