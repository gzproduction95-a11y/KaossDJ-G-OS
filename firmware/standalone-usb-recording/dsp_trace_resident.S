/* Overlay specifically for the factory second-stage record at 00e9e79a.
   Only the three explicitly named intervals are installed by the offline verifier. */
.text
.Lbase:
.macro jump_abs target
.short (0x2000 | (((\target - 0xe9e79a - (. - .Lbase))/2) & 0xfff))
.endm
    P4.L = 0x3d28;
    P4.H = 0xff80;
    [SP+0x30] = R0;
    P5 = R0;
    P0 = P4;
    .short 0xe109, (-0x1866 + (.Ltable - .Lbase))
    P1.H = 0xe9;
    R1 = 1;
    R2 = 13;
.Lget:
    R0 = [P0];
    CC = R0 == 0;
    R3 = W[P1++] (Z);
    IF !CC JUMP .Lnext (BP);
    [P0] = R1;
    R3.H = 0xff80;
    [P0+0x34] = R3;
.Lnext:
    P0 += 4;
    R2 += -1;
    CC = R2 == 0;
    IF !CC JUMP .Lget (BP);
    jump_abs 0xe9e8c6
.Ltable:
    .short 0x3bb4, 0x3bc8, 0x2bc8, 0x2bd8, 0x2ca8, 0x2cb8, 0x2db0
    .short 0x2dc0, 0x3a84, 0x3a9c, 0x3a8c, 0x3aa4, 0x0aa0

.global trace_resident_input
trace_resident_input:
.ifdef TRACE_MASTER
    /* The final CALL in the Standalone callback passes the active object in
       both R0 and the caller's R7. This is a void callback. Give the
       factory routine its own outgoing argument slots before calling it. */
    [--SP] = RETS;
    SP += -12;
    .set .Lmaster_delta, (0xe9e63e - 0xe9e79a - (. - .Lbase))/2
    .short (0xe300 | ((.Lmaster_delta >> 16) & 0xff))
    .short (.Lmaster_delta & 0xffff)
    SP += 12;
    P1.L = 0xe8a0; P1.H = 0xe9;
    R1 = [P1];
    CC = R1 == 0;
    IF CC JUMP .Lmaster_exit;
    P1 = R1;
    R3 = [P1+8];
    R2 = [P1+4];
    CC = R3 < R2 (IU);
    IF !CC JUMP .Lmaster_exit;
    /* This descriptor is allocated privately with capacity 576 and can
       only advance in multiples of four. */
    [--SP] = P3;
    P3.L = 0x0040; P3.H = 0xff90;
    P0 = R7;
    P2 = [P0+4];
    P0 = [P0];
    R2 = [P1];
    BITCLR(R2,0);               /* tag is on the descriptor, not the address */
    R0 = R3 << 5;
    R0 = R0 + R2;
    P1 = R0;
    R0 = 4;
.Lmaster_frame:
    R2 = [P0+4];  [P1++] = R2;
    R2 = [P0+12]; [P1++] = R2;
    R2 = [P2+4];  [P1++] = R2;
    R2 = [P2+12]; [P1++] = R2;
    R2 = [P3+32]; [P1++] = R2;
    R2 = [P3+36]; [P1++] = R2;
    R2 = [P3++];  [P1++] = R2;
    R2 = [P3++];  [P1++] = R2;
    P0 += 16;
    P2 += 16;
    R0 += -1;
    CC = R0 == 0;
    IF !CC JUMP .Lmaster_frame;
    SSYNC;
    P0 = R1;
    R3 += 4;
    [P0+8] = R3;
    P3 = [SP++];
.Lmaster_exit:
    RETS = [SP++];
    RTS;
    .org (0xe860-0xe79a)
.else
    P0.L = 0xe8a0; P0.H = 0xe9;
    R1 = [P0];
    CC = R1 == 0;
    IF CC JUMP .Linput (BP);
    [--SP] = RETS;
    [--SP] = R0;
    CALL .Lsample;
    R0 = [SP++];
    RETS = [SP++];
.Linput:
    jump_abs 0xe9e792
.Lsample:
.include "dsp_trace_rx.S"
.endif

.global trace_resident_mode_tail
trace_resident_mode_tail:
    /* E9DE7C calls this mode function with the received B6 70 value
       in callee-saved R6. The stock active-object setter preserves it.
       7F is the original startup message. 7E still selects Standalone
       and additionally asks the passive sampler to open its window. */
    R1 = 126 (Z);
    CC = R6 == R1;
    IF !CC JUMP .Lexit;
    P5.L = 0xe8a0; P5.H = 0xe9;
    R1 = [P5];
    CC = R1 == 0;
    IF !CC JUMP .Lexit;
    R7 = R0;
    R0 = 3;
    R1 = 18448 (Z);
    .short 0xe300
    .short ((0xea0fb0 - 0xe9e79a - (. - .Lbase - 2))/2)
    CC = R0 == 0;
    IF CC JUMP .Lrestore;
    P0 = R0;
    R1 = R0;
.ifdef TRACE_MASTER
    R1 += 13;                  /* low bit distinguishes the Master columns */
.else
    R1 += 12;
.endif
    [P0] = R1;
    R1 = 576 (Z); [P0+4] = R1;
    R1 = 0; [P0+8] = R1;
    SSYNC;
    [P5] = R0;
.Lrestore:
    R0 = R7;
.Lexit:
    JUMP.S .Lfinish_mode;

.org (0xe8a0-0xe79a)
    /* A dedicated aligned cache line for the descriptor pointer. */
    .space 32, 0
.Lfinish_mode:
    SP += 12;
    jump_abs 0xe9ebfe
.org (0xe8c6-0xe79a)
