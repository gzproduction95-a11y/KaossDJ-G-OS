/* Caller holds the frozen 96-frame buffer until this returns. Diagnostic
   only. Compare the left return to both ADC lanes, either polarity.
   A unity-gain probe is meaningful only for Q13=8192 or pilot mode.
   No raw samples go to the host. */
.text
    P0 = [P3];
    P1 = P0;
    R0 = 1032 (Z);
    P2 = R0;
    P2 = P0 + P2;
    R7 = 130 (Z);
    R6 = -1;
    R5 = 0;
.Loffset:
    R4 = 0;
    R3 = 0;
    R2 = 8;
.Lframe:
    R0 = [P1];
    R1 = [P2];
    R0 >>>= 8;
    R1 >>>= 8;
    P1 += 16;
    P2 += 16;
    R0 = R0 - R1;
    R1 <<= 1;
    R1 = R0 + R1;
    R0 = ABS R0;
    R1 = ABS R1;
    R4 = R4 + R0;
    R3 = R3 + R1;
    R2 += -1;
    CC = R2 == 0;
    IF !CC JUMP .Lframe;
    R0 = 130 (Z);
    R0 = R0 - R7;
    CC = R3 < R4 (IU);
    IF !CC JUMP .Lregular;
    BITSET(R0,8);
    R4 = R3;
.Lregular:
    CC = R4 < R6 (IU);
    IF CC R6 = R4;
    IF CC R5 = R0;
    P2 += -64;
    P2 += -64;
    P1 = P0;
    P1 += 4;
    CC = BITTST(R7,0);
    IF !CC JUMP .Lnext;
    P0 += 16;
    P1 = P0;
.Lnext:
    R7 += -1;
    CC = R7 == 0;
    IF !CC JUMP .Loffset;
    R6 >>= 3;
    R1 = 32767 (Z);
    CC = R1 < R6 (IU);
    IF CC R6 = R1;
    R6 <<= 9;
    R0 = [P3+8];
    R0 <<= 24;
    R0 = R0 | R6;
    R0 = R0 | R5;
    [P3+28] = R0;
    R0 = [P3+16];
    R0 += 3;
    [P3+24] = R0;
    RTS;
