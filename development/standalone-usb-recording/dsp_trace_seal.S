/* Background finalizer, R0 -> {status, sid, allocation, total, allocated_bytes,
   processed, raw_crc}. Owner initializes status=0, sid, allocation and size.
   Status 0 waits for the last complete four-frame callback, 2 calculates,
   1 publishes the first four words to dsp_trace_tx. Return 0=defer, 1=ready,
   -1=invalid. Do not reuse the session/allocation until all reads finish. */
.text
.align 2
.global dsp_trace_seal
dsp_trace_seal:
    [--SP] = (R7:4, P5:3);
    CC = R0 == 0;
    IF CC JUMP .Linvalid;
    R1 = 3;
    R1 = R0 & R1;
    CC = R1 == 0;
    IF !CC JUMP .Linvalid;
    P3 = R0;
    R4 = [P3];
    CC = R4 == 1;
    IF CC JUMP .Lready;
    CC = R4 == 0;
    IF CC JUMP .Lcheck;
    CC = R4 == 2;
    IF !CC JUMP .Linvalid;
.Lcheck:
    R0 = [P3 + 4];             /* 14-bit sender session. */
    R0 >>= 14;
    CC = R0 == 0;
    IF !CC JUMP .Linvalid;
    R0 = [P3 + 8];
    CC = R0 == 0;
    IF CC JUMP .Linvalid;
    R1 = 3;
    R1 = R0 & R1;
    CC = R1 == 0;
    IF !CC JUMP .Linvalid;
    P4 = R0;
    R1 = [P3 + 16];
    R2 = 16;
    CC = R1 < R2 (IU);
    IF CC JUMP .Linvalid;
    R2 = R0 + R1;
    CC = R2 < R0 (IU);
    IF CC JUMP .Linvalid;
    R0 += 12;
    R3 = [P4];
    CC = R0 == R3;            /* The sampler's PCM is directly after the header. */
    IF !CC JUMP .Linvalid;
    R0 = [P4 + 4];            /* capacityFrames */
    R2 = R0 >> 16;            /* maximum 65535, so one file fits sender's 21 bits */
    CC = R2 == 0;
    IF !CC JUMP .Linvalid;
    R2 = 4;
    CC = R0 < R2 (IU);
    IF CC JUMP .Linvalid;
    R2 = R0 << 5;
    R2 += 16;
    CC = R1 < R2 (IU);        /* allocation must include potential tail and CRC */
    IF CC JUMP .Linvalid;
    R5 = [P4 + 8];            /* committedFrames */
    CC = R5 <= R0 (IU);
    IF !CC JUMP .Linvalid;
    R1 = 3;
    R1 = R5 & R1;
    CC = R1 == 0;
    IF !CC JUMP .Linvalid;
    R0 = R0 - R5;
    R1 = 4;
    CC = R0 < R1 (IU);
    IF !CC JUMP .Lwait;
    R5 <<= 5;
    R5 += 12;                 /* CRC input size, header plus committed PCM */
    CC = R4 == 0;
    IF !CC JUMP .Lresume;
    R6 = 0; R2 = -1;
    R0 = 2; [P3] = R0;
    JUMP .Lslice;
.Lresume:
    R6 = [P3 + 20];
    CC = R6 < R5 (IU);
    IF !CC JUMP .Linvalid;
    R2 = [P3 + 24];
.Lslice:
    P5 = R6;
    P5 = P5 + P4;
    R4 = R5 - R6;
    R0 = 96;
    R4 = MIN(R4, R0);
    R6 = R6 + R4;
    R7.L = 0x8320; R7.H = 0xedb8;
.Lbyte:
    R0 = B[P5++] (Z);
    R2 = R2 ^ R0;
    R3 = 8;
.Lbit:
    CC = BITTST(R2,0);
    R2 >>= 1;
    R0 = R2 ^ R7;
    IF CC R2 = R0;
    R3 += -1;
    CC = R3 == 0;
    IF !CC JUMP .Lbit (BP);
    R4 += -1;
    CC = R4 == 0;
    IF !CC JUMP .Lbyte (BP);
    [P3 + 20] = R6;
    [P3 + 24] = R2;
    CC = R6 == R5;
    IF !CC JUMP .Lwait;
    R2 = ~R2;
    [P5] = R2;                /* little-endian CRC32 at end of the same storage */
    R5 += 4;
    [P3 + 12] = R5;
    SSYNC;
    R0 = 1;
    [P3] = R0;                /* publish only after the checksum and byte count */
.Lready:
    R0 = 1;
    JUMP .Lexit;
.Linvalid:
    R0 = -1;
    JUMP .Lexit;
.Lwait:
    R0 = 0;
.Lexit:
    (R7:4, P5:3) = [SP++];
    RTS;
