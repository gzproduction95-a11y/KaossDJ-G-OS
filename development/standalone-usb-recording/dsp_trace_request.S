/* Control Change call in the original E9DF02 dispatcher. R0–R2 and the
   value at SP+12 are the unmodified 1.06 arguments. The extra word at +28
   stores the pending low digit plus one. */
.text
.global dsp_trace_request
.macro request_state
    .short 0xe108, REQUEST_STATE_LO   /* P0.L */
    .short 0xe148, REQUEST_STATE_HI   /* P0.H */
.endm
dsp_trace_request:
    R3 = 6;
    CC = R1 == R3;
    IF !CC JUMP .Lstock;
    R3 = 0x72;
    CC = R2 == R3;
    IF CC JUMP .Lcandidate;
    R3 = 0x73;
    CC = R2 == R3;
    IF !CC JUMP .Lstock;
.Lcandidate:
    P0.L = 0x3db0;
    P0.H = 0xff80;
    R3 = B[P0] (Z);
    CC = R3 == 1;
    IF !CC JUMP .Lstock;
    R3 = 0x72;
    CC = R2 == R3;
    IF CC JUMP .Llow;
    request_state
    R1 = [P0+28];
    R2 = 0;
    [P0+28] = R2;             /* High digit commits at most once. */
    CC = R1 == 0;
    IF CC JUMP .Ldone;
    R0 = [SP+12];
    R2 = 127;
    CC = R2 < R0 (IU);
    IF CC JUMP .Ldone;
    R0 <<= 7;
    R1 = R1 + R0;
    R1 += -1;
    R2 = 0x2000 (Z);
    CC = R2 <= R1 (IU);
    IF CC JUMP .Lbind;
    R2 = 1317 (Z);
    CC = R2 < R1 (IU);
    IF CC JUMP .Ldone;
    R0 = [P0+8];              /* No work before the native allocation exists. */
    CC = R0 == 0;
    IF CC JUMP .Ldone;
    JUMP.S .Lsend;
.Lbind:
    R1 = R1 - R2;              /* Upper half of command space binds a session. */
    CC = R1 == 0;
    IF CC JUMP .Ldone;
    R0 = [P0+4];
    CC = R0 == 0;
    IF !CC JUMP .Ldone;        /* Published data are immutable until reboot. */
    P1.L = 0xe8a0;
    P1.H = 0xe9;
    R0 = [P1];
    CC = R0 == 0;
    IF CC JUMP .Ldone;
    [P0+8] = R0;
    R0 = 18448 (Z);
    [P0+16] = R0;
    [P0+4] = R1;
    RTS;
.Llow:
    request_state
    R0 = [SP+12];
    R3 = 127;
    CC = R3 < R0 (IU);
    IF CC JUMP .Ldone;
    R0 += 1;
    [P0+28] = R0;
.Ldone:
    RTS;
.Lsend:
    R0 = R1 << 4;
    R1 <<= 1;
    R1 = R0 - R1;             /* 14 bytes in each full fragment. */
    R0 = P0;
    .short 0xe109, REQUEST_STEP_LO    /* P1.L */
    .short 0xe149, REQUEST_STEP_HI    /* P1.H */
    JUMP (P1);
.Lstock:
    P0.L = 0xdb74;
    P0.H = 0xe9;
    JUMP (P0);
