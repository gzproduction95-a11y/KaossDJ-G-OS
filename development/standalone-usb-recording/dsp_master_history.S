.text
/* Called once, outside the audio callback, with a measured delay in frames.
   Publish a fully initialized object. Existing instances survive duplicate
   requests and are owned until DSP reset. Placement of this setup routine
   in the boot image and the board-side caller are still under investigation. */
.global prepare_master_history
prepare_master_history:
    R1 = 64;
    CC = R0 <= R1 (IU);
    IF !CC JUMP .Lrefuse;
    P0.L = 0xe918;
    P0.H = 0xe9;
    R1 = [P0];
    CC = R1 == 0;
.ifdef MASTER_REARM
    IF !CC JUMP .Lrearm;
.else
    IF !CC JUMP .Lrefuse;
.endif
    [--SP] = RETS;
    [--SP] = R4;
    R4 = R0 << 3;
    R1 = R4;
.ifdef MASTER_GATE
.ifdef MASTER_STREAM_MARKER
    R1 += 60;
.else
    R1 += 32;
.endif
.else
    R1 += 16;
.endif
    R0 = 3;
    P1.L = 0x0fb0;
    P1.H = 0xea;
    CALL (P1);
    CC = R0 == 0;
    IF CC JUMP .Ldone;
    P0 = R0;
    R2 = R0;
.ifdef MASTER_GATE
.ifdef MASTER_STREAM_MARKER
    R2 += 60;
.else
    R2 += 32;
.endif
.else
    R2 += 16;
.endif
    R1 = R2 + R4;
    [P0+4] = R2;
    [P0+8] = R1;
    R1 = 0;
    [P0+12] = R1;
.ifdef MASTER_GATE
    [P0+16] = R1;  /* Next expected block token. Zero requires a new session. */
    [P0+20] = R1;  /* Last accepted signed Q13 gain. */
    R3 = R4 >> 3;
    R3 += 3;
    R3 >>= 2;
    [P0+24] = R3;  /* Let the native dry path run while the A history fills. */
    [P0+28] = R1;  /* Consecutive restored dry frames verified during rollback. */
.endif
    [P0] = R1;
    CC = R4 == 0;
    IF CC JUMP .Lpublish;
    [P0] = R2;
    P1 = R2;
.Lclear:
    [P1++] = R1;
    R4 += -4;
    CC = R4 == 0;
    IF !CC JUMP .Lclear;
.Lpublish:
    SSYNC;
    P0.L = 0xe918;
    P0.H = 0xe9;
    [P0] = R0;
    SSYNC;
.Ldone:
    R4 = [SP++];
    RETS = [SP++];
    RTS;
.ifdef MASTER_REARM
.Lrearm:
    P1 = R1;
    R1 = [P1+12];
    CC = BITTST(R1, 1);  /* Active reconstruction forbids replacing the seed. */
    IF CC JUMP .Lrefuse;
    R2 = [P1+8];
    R1 = [P1+4];
    R2 = R2 - R1;
    R0 <<= 3;
    CC = R0 == R2;
    IF !CC JUMP .Lrefuse;
    /* The ring kept receiving ADC samples during native dry operation. */
    R1 = 0;
    [P1+28] = R1;
    [P1+12] = R1;
    /* The UART caller synchronizes before publishing the next token. */
    R0 = P1;
    RTS;
.endif
.Lrefuse:
    R0 = 0;
    RTS;
