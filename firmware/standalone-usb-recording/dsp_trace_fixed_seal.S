/* CRC producer for the fixed 576-frame resident sampler only.
   Context ABI is the same as dsp_trace_seal.S. The foreground supplies
   its own aligned context and the sampler's original heap allocation. */
.text
.align 2
.global dsp_trace_fixed_seal
dsp_trace_fixed_seal:
    [--SP] = (R7:4, P5:3);
    P3 = R0;
    R4 = [P3];
    CC = R4 == 1;
    IF CC JUMP .Lexit;
    CC = R4 == 0;
    IF CC JUMP .Lgeometry;
    CC = R4 == 2;
    IF !CC JUMP .Lbad;
.Lgeometry:
    R1 = [P3+16];
    R0 = 18448 (Z);
    CC = R0 == R1;
    IF !CC JUMP .Lbad;
    P4 = [P3+8];
    R0 = P4;
    CC = R0 == 0;
    IF CC JUMP .Lbad;
.ifdef TRACE_MASTER
    R0 += 13;
.else
    R0 += 12;
.endif
    R1 = [P4];
    CC = R0 == R1;
    IF !CC JUMP .Lbad;
    R5 = 576 (Z);
    R1 = [P4+4];
    CC = R1 == R5;
    IF !CC JUMP .Lbad;
    R1 = [P4+8];
    CC = R1 == R5;
    IF !CC JUMP .Lwait;
    R5 = 18444 (Z);
    R6 = 0;
    R2 = -1;
    CC = R4 == 2;
    IF !CC JUMP .Lcalculate;
    R6 = [P3+20];
    R2 = [P3+24];
    CC = R6 < R5 (IU);
    IF !CC JUMP .Lbad;
.Lcalculate:
    P5 = R6;
    P5 = P4+P5;
    R4 = R5-R6;
    R0 = 96;
    R4 = MIN(R4,R0);
    R6 = R6+R4;
    R7.L = 0x8320;
    R7.H = 0xedb8;
.Lbyte:
    R0 = B[P5++] (Z);
    R2 = R2^R0;
    R3 = 8;
.Lbit:
    CC = BITTST(R2,0);
    R2 >>= 1;
    R0 = R2^R7;
    IF CC R2 = R0;
    R3 += -1;
    CC = R3 == 0;
    IF !CC JUMP .Lbit (BP);
    R4 += -1;
    CC = R4 == 0;
    IF !CC JUMP .Lbyte (BP);
    [P3+20] = R6;
    [P3+24] = R2;
    CC = R6 == R5;
    IF CC JUMP .Lpublish;
    R0 = 2;
    [P3] = R0;
.Lwait:
    R0 = 0;
    JUMP .Lreturn;
.Lpublish:
    R2 = ~R2;
    [P5] = R2;
    R5 += 4;
    [P3+12] = R5;
    SSYNC;
    R4 = 1;
    [P3] = R4;
.Lexit:
    R0 = R4;
    JUMP .Lreturn;
.Lbad:
    R0 = -1;
.Lreturn:
    (R7:4, P5:3) = [SP++];
    RTS;
