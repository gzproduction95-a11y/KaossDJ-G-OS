/* Private Standalone commands carried by the factory MIDI-style UART
   dispatcher. BEGIN starts a new frame, DATA carries nine seven-bit digits,
   and END carries their checksum. No audio state changes until END verifies
   all fields. Foreground initializes the history, publishes the agreed gain,
   then publishes the token. A foreground poll replies with the full seed
   and flags once the sound callback can hold A at the agreed gain. */
.text
.global dsp_master_session
.equ SESSION_BEGIN, 0x72
.equ SESSION_DIGIT, 0x73
.equ SESSION_END, 0x74
.equ SESSION_POLL, 0x75
.ifdef MASTER_REARM
.equ SESSION_STATE_LO, 0xfdd4
.else
.equ SESSION_STATE_LO, 0xfdd0
.endif
.macro status_byte value
    R1 = \value (Z);
    B[P1++] = R1;
.endm
dsp_master_session:
.Lsession_entry:
    R3 = 6;
    CC = R1 == R3;
    IF !CC JUMP .Lstock;
    R3 = SESSION_BEGIN;
    CC = R2 < R3 (IU);
    IF CC JUMP .Lstock;
    R3 = SESSION_POLL;
    CC = R3 < R2 (IU);
    IF CC JUMP .Lstock;
    P0.L = 0x3db0;
    P0.H = 0xff80;
    R3 = B[P0] (Z);
    CC = R3 == 1;
    IF !CC JUMP .Lstock;

    P0.L = SESSION_STATE_LO;
    P0.H = 0xe7;
    R0 = [SP+12];
    R3 = 127 (Z);
    CC = R3 < R0 (IU);
    IF CC JUMP .Lclear;
    R3 = SESSION_POLL;
    CC = R2 == R3;
    IF CC JUMP .Lpoll;
    R3 = SESSION_BEGIN;
    CC = R2 == R3;
    IF CC JUMP .Lbegin;
    R3 = SESSION_DIGIT;
    CC = R2 == R3;
    IF CC JUMP .Ldigit;
    R1 = [P0];
    R2 = 0;
    [P0] = R2;
    R2 = 10;
    CC = R1 == R2;
    IF !CC JUMP .Ldone;
    R1 = [P0+4];
    CC = R0 == R1;
    IF !CC JUMP .Ldone;
    JUMP .Lverify;
.Lbegin:
    R1 = 0x4d (Z);
    CC = R0 == R1;
    IF !CC JUMP .Lclear;
    R1 = 1;
    [P0] = R1;
    [P0+4] = R0;
    RTS;
.Ldigit:
    R1 = [P0];
    CC = R1 == 0;
    IF CC JUMP .Ldone;
    R2 = 10;
    CC = R1 < R2 (IU);
    IF !CC JUMP .Lclear;
    P1 = R1;
    P1 = P1 + P0;
    B[P1+7] = R0;
    R1 += 1;
    [P0] = R1;
    R1 = [P0+4];
    R2 = R1 >> 6;
    R1 <<= 1;
    BITCLR(R1, 7);
    R1 = R1 | R2;
    R1 = R1 ^ R0;
    [P0+4] = R1;
    RTS;
.Lclear:
    R1 = 0;
    [P0] = R1;
.Ldone:
    RTS;
.Lverify:
    [--SP] = RETS;
    [--SP] = (R7:4);
    P1 = P0;
    P1 += 12;
    R4 = B[P1--] (Z);
    R1 = 15;
    CC = R1 < R4 (IU);
    IF CC JUMP .Lrestore;
    .rept 4
    R1 = B[P1--] (Z);
    R4 <<= 7;
    R4 = R4 | R1;
    .endr
    CC = R4 == 0;
    IF CC JUMP .Lrestore;
    R1 = -1;
    CC = R4 == R1;
    IF CC JUMP .Lrestore;
    R5 = B[P0+15] (Z);
    R1 = 3;
    CC = R1 < R5 (IU);
    IF CC JUMP .Lrestore;
    R5 <<= 14;
    R1 = B[P0+14] (Z);
    R1 <<= 7;
    R5 = R5 | R1;
    R1 = B[P0+13] (Z);
    R5 = R5 | R1;
    R5 = R5.L (X);
    R0 = B[P0+16] (Z);
    R1 = 125 (Z);
    CC = R1 < R0 (IU);
    IF CC JUMP .Lrollback;
.ifdef MASTER_REARM
    R1 = [P0+20];
    CC = R4 == R1;
    IF CC JUMP .Lrestore;
.endif
.ifdef MASTER_AUTOCAL
.ifdef R4_STATUS
    P1 = P0;
    P1.L = MASTER_AUTO_HELPER_LO;
.else
    P1.L = MASTER_AUTO_HELPER_LO;
    P1.H = 0xe7;
.endif
    CALL (P1);
.else
    P1.L = 0xfe00;
    P1.H = 0xe7;
    CALL (P1);
    CC = R0 == 0;
    IF CC JUMP .Lrestore;
    P1.L = SESSION_STATE_LO;
    P1.H = 0xe7;
    [P1+20] = R4;
    P0 = R0;
    [P0+20] = R5;
    SSYNC;
    [P0+16] = R4;
    SSYNC;
.endif
    JUMP .Lrestore;
.Lrollback:
.ifdef MASTER_REARM
    P1.L = 0xfec4;
.else
    P1.L = 0xfeb0;
.endif
    P1.H = 0xe7;
    CALL (P1);
.Lrestore:
    (R7:4) = [SP++];
    RETS = [SP++];
    RTS;
.Lpoll:
    R1 = 0x4d (Z);
    CC = R0 == R1;
    IF !CC JUMP .Ldone;
.ifdef MASTER_AUTOCAL
    [--SP] = RETS;
.ifdef R4_STATUS
    P1 = P0;
    P1.L = MASTER_AUTO_HELPER_LO + 8;
.else
    P1.L = MASTER_AUTO_HELPER_LO + 8;
    P1.H = 0xe7;
.endif
    CALL (P1);
    RETS = [SP++];
.endif
.ifdef R4_STATUS
    P1 = P0;
    P1.L = 0xf980;
    R1 = [P1+8];
    CC = R1 == 0;
    IF !CC JUMP .Ldiagnose;
.endif
    P2.L = 0xe918;
    P2.H = 0xe9;
    P2 = [P2];
    CC = P2 == 0;
.ifdef R4_STATUS
    IF CC JUMP .Ldiagnose;
.else
    IF CC JUMP .Ldone;
.endif
.ifdef MASTER_AUTOCAL
    R1 = [P2+24];
    CC = R1 == 0;
    IF !CC JUMP .Ldone;
.endif
    R3 = [P2+12];
    CC = R3 == 0;
.ifdef MASTER_REARM
    R1 = 2;
    IF CC R3 = R1;       /* Announce readiness while leaving the mixer dry. */
.else
    IF CC JUMP .Ldone;
.endif
.ifdef R6_PROBE
    .short 0x2000 | (((0xf6ea-0xfc00-(.-.Lsession_entry))/2)&0xfff)
.else
    R0 = [P0+20];
.endif
.Lencode:
    [--SP] = RETS;
    [--SP] = R4;
    SP += -24;
    P1 = SP;
    status_byte 0xb6
    status_byte SESSION_BEGIN
    status_byte 0x4d
    R2 = 5;
    R4 = R3;
.Lreply:
    status_byte 0xb6
    status_byte SESSION_DIGIT
    R1 = 127 (Z);
    R1 = R1 & R0;
    B[P1++] = R1;
    R4 = R4 ^ R1;
    R0 >>= 7;
    R2 += -1;
    CC = R2 == 0;
    IF !CC JUMP .Lreply;
    status_byte 0xb6
    status_byte SESSION_END
    B[P1++] = R4;
    status_byte 0xb6
    status_byte SESSION_POLL
    B[P1++] = R3;
    R0 = SP;
.ifdef R4_STATUS
    R1 = 24;
.else
    R1 = 24 (Z);
.endif
    P1.L = 0x4cce;
    P1.H = 0xb0;
    CALL (P1);             /* Original foreground UART FIFO sender. */
    SP += 24;
    R4 = [SP++];
    RETS = [SP++];
    RTS;
.ifdef R4_STATUS
.Ldiagnose:
    .short (0x3000 - (0x6c + (. - .Lsession_entry))/2) /* JUMP.S E7FB94 */
.endif
.Lstock:
    P0.L = 0xdb74;
    P0.H = 0xe9;
    JUMP (P0);
