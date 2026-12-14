/* Loaded at E7F6E8. A completed calibration allocation supplies storage
   for one frozen 4-frame SPORT snapshot. The gate always gets its input. */
.text
.Lbase:
    JUMP.S .Lcapture;
    JUMP.S .Lreport;
    JUMP.S .Lfailed;
.Lcapture:
    /* R0 is the native audio object, P1 the calibration state. */
    R1 = [P1+24];
    CC = R1 == 3;
    IF !CC JUMP .Lgate;
    R1 = [P1+4];
    R2 = 513 (Z);
    CC = R1 < R2 (IU);
    IF !CC JUMP .Lgate;
    R1 += 1;
    CC = R1 == R2;
    IF !CC JUMP .Lpublish;
    P0 = R0;
    P2 = [P1];
    [--SP] = P1;
    P1 = [P0];
    P0 = [P0+4];
    R3 = 16;
.Lcopy:
    R2 = [P1++];
    [P2] = R2;
    R2 = [P0++];
    [P2+64] = R2;
    P2 += 4;
    R3 += -1;
    CC = R3 == 0;
    IF !CC JUMP .Lcopy;
    P1 = [SP++];
    SSYNC;
.Lpublish:
    [P1+4] = R1;
.Lgate:
    .short 0x2000 | (((0xe7ff08-0xe7f6e8-(.-.Lbase))/2)&0xfff)

.Lreport:
    /* R3 is the regular phase. Interleave it with frozen snapshot words. */
    R0 = [P0+20];
    P1 = P0;
    P1.L = 0xf980;
    R1 = [P1+4];
    R2 = 513 (Z);
    CC = R1 == R2;
    IF !CC JUMP .Lreply;
    R1 = [P1+32];
    R2 = R1 >> 1;
    BITTGL(R1,0);
    CC = BITTST(R1,0);
    IF CC JUMP .Lsave;   /* Every other poll remains a regular ACK. */
    R3 = 80 (Z);
    R3 = R3 + R2;
    CC = R2 == 0;
    IF CC JUMP .Ladvance;
    P2 = [P1];
    R2 <<= 2;
    R0 = P2; R0 = R0 + R2; P2 = R0;
    R0 = [P2-4];
.Ladvance:
    R1 += 2;
    R2 = 66 (Z);
    CC = R1 == R2;
    R2 = 0;
    IF CC R1 = R2;
.Lsave:
    [P1+32] = R1;
.Lreply:
    .short 0x2000 | (((R6_ENCODE-0xe7f6e8-(.-.Lbase))/2)&0xfff)

.Lfailed:
    /* Keep a phase-specific error when calibration still fails. */
    R0 = [P3+8];
    R0 <<= 24;
    R1.L = 0xfe00;
    R1.H = 0xff;
    R0 = R0 | R1;
    [P3+28] = R0;
    R0 = [P3+16];
    R0 += 3;
    [P3+24] = R0;
    RTS;
