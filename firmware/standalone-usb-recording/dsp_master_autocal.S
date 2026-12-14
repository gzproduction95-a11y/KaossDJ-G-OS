/* Reserved DSP heap tail. The UART foreground owns a pending request and
   the native audio callback fills only its capture buffer. Dispatcher
   entry points at +0, +4 and +8 are begin, audio callback, and poll. */
.text
    JUMP.L .Lauto_begin;
    JUMP.L .Lauto_audio;
    JUMP.L .Lauto_poll;

.macro auto_state preg
    \preg\().L = MASTER_AUTO_STATE_LO;
    \preg\().H = 0xe7;
.endm

.Lauto_begin:
    /* Called after the existing request checksum/seed checks. R4 is
       the token, R5 the current factory A gain, R0 the action byte. */
    R2 = 65 (Z);
    CC = R2 == R0;
    IF !CC JUMP .Lauto_return;
    auto_state P0
    R2 = [P0+8];
    CC = R2 == R4;
    IF CC JUMP .Lauto_return;

    P2.L = 0xe918;
    P2.H = 0xe9;
    P2 = [P2];
    CC = P2 == 0;
    IF CC JUMP .Lauto_clear;
    R2 = [P2+12];
    CC = BITTST(R2, 1);
    IF CC JUMP .Lauto_return;
.Lauto_clear:
.ifdef R4_STATUS
    R2 = 1;
    [P0+24] = R2;
    [P0+28] = R4;
.endif
    R2 = 0;
.ifdef R4_STATUS
    [P0+32] = R2;
.endif
    [P0+8] = R2;
    SSYNC;
    R0 = [P0];
    CC = R0 == 0;
    IF !CC JUMP .Lauto_publish;

    [--SP] = RETS;
    R0 = 3;
    R1 = 1600 (Z);
    P1.L = 0x0fb0;
    P1.H = 0xea;
    CALL (P1);
    RETS = [SP++];
    CC = R0 == 0;
    IF CC JUMP .Lauto_return;
    auto_state P0
    [P0] = R0;
.Lauto_publish:
.ifdef R4_STATUS
    R2 = 2;
    [P0+24] = R2;
.endif
    R2 = 0;
    [P0+4] = R2;
    [P0+16] = R2;
    [P0+12] = R5;
    [P0+20] = R4;
    SSYNC;
    [P0+8] = R4;
.Lauto_return:
    RTS;

.Lauto_audio:
    auto_state P1
    R2 = [P1+8];
    CC = R2 == 0;
    IF CC JUMP .Lauto_gate;
    R2 = [P1+16];
    CC = R2 == 0;
    IF !CC JUMP .Lauto_mode;
    R3 = [P1+12];
    CC = R3 == 0;
    IF CC JUMP .Lauto_choose_pilot;
    P2 = R0;
    P2 = [P2+4];
    R2 = [P2+4];
    R3 = [P2+12];
    R2 = R2 | R3;
    R2 >>= 8;
    CC = R2 == 0;
    IF CC JUMP .Lauto_choose_pilot;
    R2 = 1;
    JUMP .Lauto_save_mode;
.Lauto_choose_pilot:
    R2 = 2;
.Lauto_save_mode:
    [P1+16] = R2;
.Lauto_mode:
    CC = R2 == 2;
    IF CC JUMP .Lauto_pilot;
    [--SP] = RETS;
    [--SP] = R0;
    R1 = P1;
    P2.L = MASTER_AUTO_SAMPLER_LO;
    P2.H = 0xe7;
    CALL (P2);
    R0 = [SP++];
    RETS = [SP++];
.Lauto_gate:
.ifdef R6_PROBE
    P2.L = 0xf6e8;
    P2.H = 0xe7;
    JUMP (P2);
.else
    P1.L = 0xff08;
    P1.H = 0xe7;
    JUMP (P1);
.endif
.Lauto_pilot:
    R1 = P1;
    P2.L = MASTER_AUTO_PILOT_LO;
    P2.H = 0xe7;
    JUMP (P2);

.Lauto_poll:
    auto_state P1
    R2 = [P1+8];
    CC = R2 == 0;
    IF CC JUMP .Lauto_return;
    R2 = [P1+4];
    R3 = [P1+16];
    CC = R3 == 2;
    R0 = 96 (Z);
    R3 = 160 (Z);
    IF CC R0 = R3;
    CC = R0 == R2;
    IF !CC JUMP .Lauto_return;
    [--SP] = RETS;
    [--SP] = (R7:4, P5:3);
    [--SP] = P0;
    P3 = P1;
    SSYNC;
    R0 = [P3];
    R1 = [P3+12];
    R2 = [P3+16];
    CC = R2 == 2;
    R2 = 8192 (Z);
    IF CC R1 = R2;
    P2.L = MASTER_AUTO_SOLVER_LO;
    P2.H = 0xe7;
    CALL (P2);
    CC = R0 < 0;
    IF CC JUMP .Lauto_retry;

    P1.L = 0xfe00;
    P1.H = 0xe7;
    CALL (P1);
.ifdef R4_STATUS
.ifdef R6_PROBE
    /* Publish trace-ready after the seed and history are committed. */
.else
    R1 = 3;
    [P3+24] = R1;
.endif
.endif
    CC = R0 == 0;
    IF CC JUMP .Lauto_cancel;
    P2 = R0;
    R1 = [P3+12];
    [P2+20] = R1;
.ifdef MASTER_STREAM_MARKER
    R1 = 0;
    [P2+40] = R1;
    [P2+44] = R1;
.endif
    R2 = [P3+8];
    P1.L = 0xfdd4;
    P1.H = 0xe7;
    [P1+20] = R2;
    SSYNC;
    [P2+16] = R2;
.Lauto_cancel:
    R0 = 0;
    [P3+8] = R0;
.ifdef R6_PROBE
    [P3+4] = R0;
.ifndef MASTER_STREAM_MARKER
    [P3+32] = R0;
.endif
    R1 = 3;
    SSYNC;
    [P3+24] = R1;
.endif
    JUMP .Lauto_restore;
.Lauto_retry:
.ifdef R4_STATUS
.ifdef MASTER_RELEASE_FRAMER
    P2.L = 0xff90;
.else
.ifdef R6_PROBE
    P2.L = 0xf6ec;
.else
    P2.L = 0xf6e8;
.endif
.endif
    P2.H = 0xe7;
    CALL (P2);
.endif
    R0 = 0;
    [P3+4] = R0;
    [P3+16] = R0;
.Lauto_restore:
    SSYNC;
    P0 = [SP++];
    (R7:4, P5:3) = [SP++];
    RETS = [SP++];
    RTS;
