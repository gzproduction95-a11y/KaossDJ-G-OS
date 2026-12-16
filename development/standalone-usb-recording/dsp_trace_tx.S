/* KAOSS DJ 1.06 Blackfin background-only frozen-data sender, offline prototype.
   R0 -> four u32s: frozen (exactly 1), session, immutable byte buffer, length.
   R1 = requested byte offset. Result: bytes queued, 0 = defer, -1 = invalid.
   The owner must keep the descriptor and its buffer unchanged for this session. */
.text
.align 2
.global dsp_trace_tx

.macro field7 reg
    R0 = \reg & R3;
    B[P1++] = R0;
    R2 = R2 + R0;
    \reg >>= 7;
.endm

dsp_trace_tx:
    LINK 0;
    [--SP] = (R7:4, P5:3);
    SP += -56;                  /* 12-byte call area, 40-byte frame, padding */
    CC = R0 == 0;
    IF CC JUMP .Linvalid;
    P5 = R0;
    R0 = [P5];
    CC = R0 == 1;
    IF !CC JUMP .Ldefer;
    R5 = [P5 + 4];
    R0 = R5 >> 14;
    CC = R0 == 0;
    IF !CC JUMP .Linvalid;
    R0 = [P5 + 8];
    CC = R0 == 0;
    IF CC JUMP .Linvalid;
    R6 = [P5 + 12];
    R3 = R6 >> 21;
    CC = R3 == 0;
    IF !CC JUMP .Linvalid;
    CC = R1 < R6 (IU);
    IF !CC JUMP .Linvalid;
    R7 = R6 + R0;
    CC = R7 < R0 (IU);
    IF CC JUMP .Linvalid;
    P4 = R0;
    P0 = R1;
    P4 = P4 + P0;
    R7 = R1;
    R0 = R6 - R7;
    R4 = 14;
    R4 = MIN(R0, R4);

    P0.L = 0x3834; P0.H = 0x00e9;
    R0 = B[P0] (Z);            /* Cheap first check. Recheck under the producer lock. */
    CC = R0 == 0;
    IF !CC JUMP .Ldefer;
    P1 = SP;
    P1 += 12;
    P3 = P1;
    R0.L = 0x42f0; R0.H = 0x7821;
    [P1++] = R0;                /* F0 42 21 78 */
    R0.L = 0x727f; R0.H = 0x4b7f;
    [P1++] = R0;                /* 7F 72 7F 'K' */
    R0 = 0x44; B[P1++] = R0;
    R0 = 1; B[P1++] = R0; B[P1++] = R0;
    R2 = 0x91;                 /* Sum of 'K','D',version,type. */
    R3 = 0x7f;
    field7 R5
    field7 R5
    field7 R7
    field7 R7
    field7 R7
    field7 R6
    field7 R6
    field7 R6
    B[P1++] = R4;
    R2 = R2 + R4;
    R7 = R4;
.Lgroup:
    P0 = P1;
    P1 += 1;
    R1 = 0;
    R5 = 7;
    R6 = 1;
.Lbyte:
    R0 = B[P4++] (Z);
    CC = BITTST(R0,7);
    IF !CC JUMP .Llow;
    R1 = R1 | R6;
.Llow:
    R0 = R0 & R3;
    B[P1++] = R0;
    R2 = R2 + R0;
    R6 <<= 1;
    R7 += -1;
    CC = R7 == 0;
    IF CC JUMP .Lmask;
    R5 += -1;
    CC = R5 == 0;
    IF !CC JUMP .Lbyte;
.Lmask:
    B[P0] = R1;
    R2 = R2 + R1;
    CC = R7 == 0;
    IF !CC JUMP .Lgroup;
    R0 = -R2;
    R0 = R0 & R3;
    B[P1++] = R0;
    R0 = 0; B[P1++] = R0;
    R0 = 0xf7; B[P1++] = R0;
    R1 = P1;
    R0 = P3;
    R5 = R1 - R0;               /* Complete on-wire length, at most 39. */

    R0 = 0x17; R1 = -1;         /* Stock semaphore, try once. */
    P1.L = 0x8078; P1.H = 0xffa0; CALL (P1);
    CC = R0 == 0;
    IF CC JUMP .Ldefer;
    P0.L = 0x3834; P0.H = 0x00e9;
    R0 = B[P0] (Z);
    CC = R0 == 0;
    IF !CC JUMP .Lunlock_defer;
    P1.L = 0x4aa6; P1.H = 0x00b0; CALL (P1);
    R1 = 0x8000 (Z);
    CC = R0 == R1;              /* Leave every pending factory frame first. */
    IF !CC JUMP .Lunlock_defer;
    /* Keep this one diagnostic frame in a single contiguous DMA segment.
       Both cursors describe an empty, idle ring under factory semaphore 0x17. */
    P0.L = 0x3838; P0.H = 0x00e9;
    R0 = [P0 + 4];
    R1 = R1 - R0;
    R0 = R5;
    R0 += 2;                    /* Stock BE16 length prefix. */
    CC = R0 <= R1 (IU);
    IF CC JUMP .Lcontiguous;
    R0 = 0;
    [P0] = R0;
    [P0 + 4] = R0;
.Lcontiguous:
    R0 = P3; R1 = R5;
    CALL .Lappend_held;
    R0 = R4;
    JUMP .Ldone;
.Lunlock_defer:
    R0 = 0x17;
    P1.L = 0x82c0; P1.H = 0xffa0; CALL (P1);
.Ldefer:
    R0 = 0;
    JUMP .Ldone;
.Linvalid:
    R0 = -1;
.Ldone:
    SP += 56;
    (R7:4, P5:3) = [SP++];
    UNLINK;
    RTS;

/* Reproduce the stock B04CCE stack frame. B04D08 is the first instruction
   *after* its blocking capacity/lock paths. Its original epilogue releases
   semaphore 0x17, restores this frame, and returns to the caller above. */
.Lappend_held:
    LINK 0;
    [--SP] = (R7:5, P5:3);
    SP += -12;
    P5 = R0; R6 = R1;
    P1.L = 0x4d08; P1.H = 0x00b0; JUMP (P1);
