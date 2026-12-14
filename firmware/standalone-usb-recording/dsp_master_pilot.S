/* R0 is the factory audio object. R1 is the pending calibration state.
   The last 64 bytes of the calibration allocation form a private A RX
   bank. Never write to the actual DMA input bank. */
.text
.align 2
    [--SP] = RETS;
    [--SP] = (R7:4, P5:3);
    P3 = R0;
    P4 = R1;
.ifdef MASTER_CROSS_RETURN
    P5 = [P3];
.else
    P5 = [P3+4];
.endif
    R4 = [P4+4];
    R0 = 160 (Z);
    CC = R4 < R0 (IU);
    IF !CC JUMP .Lpilot_done;
    R0 = 1536 (Z);
    P0 = R0;
    P2 = [P4];
    P0 = P2 + P0;
    P1 = P5;
    R6 = 4;
.Lpilot_filter:
    R0 = [P1++];
    R1 = [P1++];
    R2 = [P1++];
    R3 = [P1++];
    R7 = R0 >> 8;
    R5 = 7;
    CC = R5 < R7 (IU);
    IF CC JUMP .Lpilot_copy;
    R5 = R2 >> 8;
    R7 = R7 ^ R5;
    R5 = 6;
    CC = R7 == R5;
    IF !CC JUMP .Lpilot_copy;
    CC = BITTST(R0, 8);
    IF !CC JUMP .Lpilot_copy;
    R0 = 0;
    R2 = 0;
.Lpilot_copy:
    [P0++] = R0;
    [P0++] = R1;
    [P0++] = R2;
    [P0++] = R3;
    R6 += -1;
    CC = R6 == 0;
    IF !CC JUMP .Lpilot_filter;
    P0 += -64;
.ifdef MASTER_CROSS_RETURN
    [P3] = P0;
.else
    [P3+4] = P0;
.endif
    R0 = P3;
    P1.L = 0xff08;
    P1.H = 0xe7;
    SP += -12;               /* Native callee uses caller argument slots. */
    CALL (P1);
    SP += 12;
.ifdef MASTER_CROSS_RETURN
    [P3] = P5;
.else
    [P3+4] = P5;
.endif

    R0 = 96 (Z);
    CC = R4 < R0 (IU);
    IF !CC JUMP .Lpilot_commit;
    P2 = [P4];
    R0 = R4 << 4;
    P0 = R0;
    P2 = P2 + P0;
    P0 = [P3+12];             /* Completed SPORT1 TX bank. */
    R5 = [P4+20];
    R6 = 4;
    R7 = 0x600 (Z);
.Lpilot_stamp:
    R0 = R5 << 13;
    R5 = R5 ^ R0;
    R0 = R5 >> 17;
    R5 = R5 ^ R0;
    R0 = R5 << 5;
    R5 = R5 ^ R0;
    R0 = R5 & R7;
    BITSET(R0, 8);
    R2 = R0 ^ R7;
    [P2++] = R0;
    [P2++] = R2;
    R1 = [P5];
    [P2++] = R1;
    R1 = [P5+8];
    [P2++] = R1;
    R1 = [P0];
    R3 = -1793 (X);            /* Preserve every bit except PCM24 bits 0..2. */
    R1 = R1 & R3;
    R1 = R1 | R0;
    [P0] = R1;
    R1 = [P0+8];
    R1 = R1 & R3;
    R1 = R1 | R2;
    [P0+8] = R1;
    P0 += 16;
    P5 += 16;
    R6 += -1;
    CC = R6 == 0;
    IF !CC JUMP .Lpilot_stamp;
    [P4+20] = R5;
.Lpilot_commit:
    R4 += 4;
    SSYNC;
    [P4+4] = R4;
    (R7:4, P5:3) = [SP++];
    RETS = [SP++];
    RTS;
.Lpilot_done:
    R0 = P3;
    (R7:4, P5:3) = [SP++];
    RETS = [SP++];
    P1.L = 0xff08;
    P1.H = 0xe7;
    JUMP (P1);
