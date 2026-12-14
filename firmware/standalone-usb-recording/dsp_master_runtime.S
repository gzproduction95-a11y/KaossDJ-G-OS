.text
/* Standalone 1.06 audio path. The test applies only the six mapped source
   intervals in check_dsp_master_runtime.py; do not install this sparse image. */
.Lrom0:
    R7 = 0;
    /* E9E648. The object pointer was already saved by E9E646. */
.org (0xe672-0xe648)
    [SP+0x38] = R7;
    P0 = 0;
    P0.H = 0xff90;
    P3 = P0;
    P3 += 32;
    P4 = P3;
    P4 += 32;
    P5 = P4;
    P5 += 32;
    R5 = 2;
    R6 = 4;
    P1.L = 0xe918;
    P1.H = 0xe9;
    P1 = [P1];
    CC = P1 == 0;
    IF CC JUMP .Lmasterloop;
    R7 = [P1+12];
.org (0xe69c-0xe648)
.Lmasterloop:
.org (0xe6e2-0xe648)
    R0 = [SP+0x3c];
    /* R7 now carries active, not the object. */
.org (0xe718-0xe648)
/* Keep both factory outputs. The optional copy uses P1, the active SPORT1 TX
   frame pointer, and the two post-Master values already in R0/R1. */
    P0 = [FP+0x10];
    P1 = [SP+0x3c];
    P2 = [P1+8];
    P1 = [P1+12];
    R0 = [P0++];
    R1 = [P0];
    [P5++] = R0;
    [P5++] = R1;
    P0 = [SP+0x38];
    P2 = P2+P0;
    P1 = P1+P0;
    [P2+4] = R0;
    [P2+12] = R1;
    CALL .Lcopy;
    P2 = P0;
    P0 = [SP+0x2c];
    R0 = [P0];
    R1 = [P0+4];
    R0 = -R0;
    R1 = -R1;
    [P1+4] = R0;
    [P1+12] = R1;
    P2 += 16;
    [SP+0x38] = P2;
    P0 = [SP+0x28];
    CC = R6 == 0;
    IF !CC JUMP .Lmasterloop (BP);
.org (0xe750-0xe648)
.org (0xe79a-0xe648)
.text
/* Negative 24-bit relative CALL. Both targets are in the preceding 64 KiB.
   Emit the native halfwords so the test can extract a relocation-free section. */
.macro call_earlier addr
.short -0x1c01
.short ((\addr-0xe9e79a-(.-.Lbase-2))/2)
.endm
.Lbase:
.global standalone_initialize
standalone_initialize:
    P4.L = 0x3d28;
    P4.H = 0xff80;
    [SP+0x30] = R0;
    P5 = R0;
    P0 = P4;
 /* Native P1.L immediate; GAS checks a signed halfword for this expression. */
.short 0xe109, (-0x1866+(.Ltable-.Lbase));
    P1.H = 0xe9;
    R1 = 1;
    R2 = 13;
.Leach:
    R0 = [P0];
    CC = R0 == 0;
    R3 = W[P1++] (Z);
    IF !CC JUMP .Lnextinit (BP);
    [P0] = R1;
    R3.H = 0xff80;
    [P0+0x34] = R3;
.Lnextinit:
    P0 += 4;
    R2 += -1;
    CC = R2 == 0;
    IF !CC JUMP .Leach (BP);
 /* All six factory working pointers share the same SRAM high half. */
    R3.L = 0;
    R3.H = 0xff90;
    [SP+0x34] = R3;
    P1 = R3;
    P1 += 32;
    [FP+8] = P1;
    R0 = R3;
    R0.L = 0x3464;
    [SP+0x38] = R0;
    R0 += 32;
    [SP+0x3c] = R0;
    R0 += 32;
    [FP+0x10] = R0;
    R0 += 32;
    P2 = R0;
    P4 += 0x28;
    P3 = 0;
    R4 = -256;
    R5 = -1;
    R6 = 1;
    R7 = 4;
    JUMP .Lframe;
.Ltable:
.short 0x3bb4, 0x3bc8, 0x2bc8, 0x2bd8, 0x2ca8, 0x2cb8
.short 0x2db0, 0x2dc0, 0x3a84, 0x3a9c, 0x3a8c, 0x3aa4, 0x0aa0
.Lgain:
.include "dsp_gain_reconstruction.S"
.global stereo
stereo:
.Lstereo:
 /* R0/R1 from the current raw ADC pair enter the delay ring. The oldest
   pair returns in R2/R3. A null slot denotes zero delay.
   Config words start with next slot, first slot, end and block flags. The
   physical SPORT1 assignment is a test input. */
.short 0xe10a, (-0x1866+(.Lpointer-.Lbase));
    P2.H = 0xe9;
    P2 = [P2];
    CC = P2 == 0;
    IF CC JUMP .Loff;
    [--SP] = P1;
.ifdef MASTER_CROSS_RETURN
    R0 = [P1+4];             /* History reads the original A ADC, SPORT1. */
    R1 = [P1+12];
    P1 = [P2];
.else
    P1 = [P2];
    R0 = [P0+4];
    R1 = [P0+12];
.endif
    CC = P1 == 0;
    IF CC JUMP .Lzero;
    R2 = [P1];
    R3 = [P1+4];
    [P1++] = R0;
    [P1++] = R1;
    R1 = [P2+8];
    R0 = P1;
    CC = R1 == R0;
    IF !CC JUMP .Lnext;
    P1 = [P2+4];
.Lnext:
    [P2] = P1;
    JUMP .Lready;
.Lzero:
    R2 = R0;
    R3 = R1;
.Lready:
    R0 = [P2+12];
.ifdef MASTER_GATE
    CC = BITTST(R0, 1);
    P1 = [SP++];
    IF !CC JUMP .Loff;
.else
    CC = R0 == 0;
    P1 = [SP++];
    IF CC JUMP .Loff;
.endif
    [--SP] = RETS;
    [--SP] = R3;
    R0 = R2;
    R0 >>>= 8;
.ifdef MASTER_GATE
    R1 = [P2+20];
.else
    R1 = [P0];
    R1 >>>= 8;
.endif
    CALL .Lgain;
    R0 <<= 8;
    R3 = [SP++];
    [--SP] = R0;
    R0 = R3;
    R0 >>>= 8;
.ifdef MASTER_GATE
    R1 = [P2+20];
.else
    R1 = [P0+8];
    R1 >>>= 8;
.endif
    CALL .Lgain;
    R1 = [SP++];
    R2 = R0 << 8;
    RETS = [SP++];
.ifdef MASTER_GATE
    /* Tail-call the dry verification, keeping native R1/R2 intact. */
    .short -0x1d01
.ifdef MASTER_REARM
    .short (0x10000+(0xe7fe9c-0xe9e648-(.-.Lrom0-2))/2)
.else
    .short (0x10000+(0xe7fe80-0xe9e648-(.-.Lrom0-2))/2)
.endif
.else
    RTS;
.endif
.Loff:
    R1 = [P0];
    R2 = [P0+8];
    RTS;
/* This shared word is naturally aligned at the absolute load address E9E918. */
.org (0xe918-0xe648)
.global published_pointer
published_pointer:
.Lpointer:
.long 0
.global firstframe
firstframe:
.Lframe:
/* Keep both original raw ADC passthroughs before processing either return. */
    [FP+0xc] = P2;
    R7 += -1;
    P1 = [P5+4];
    P0 = [P5+12];
    P1 = P1+P3;
    P0 = P0+P3;
    R1 = [P1+4];
    [P0] = R1;
    R0 = [P1+12];
    [P0+8] = R0;
    P2 = [P5];
    P0 = [P5+8];
    P2 = P2+P3;
    P0 = P0+P3;
    R1 = [P2+4];
    [P0] = R1;
    R0 = [P2+12];
    [P0+8] = R0;
.ifdef MASTER_CROSS_RETURN
    P0 = P2;                 /* A return SPORT0. P1 stays on SPORT1 (B return). */
    CALL .Lstereo;
    R0 = [P1];
    R3 = [P1+8];
    R0 = R0&R4;
    R3 = R3&R4;
    R0 = -R0;
    R3 = -R3;
    [SP+0x2c] = R0;
    [SP+0x28] = R3;
    R0 = R1&R4;
    R1 = R2&R4;
    R0 = -R0;
    R1 = -R1;
.else
    P0 = P1;
    P1 = P2;
    CALL .Lstereo;
    R3 = R1&R4;
    R2 = R2&R4;
    R3 = -R3;
    R2 = -R2;
    [SP+0x2c] = R3;
    [SP+0x28] = R2;
    R0 = [P1];
    R1 = [P1+8];
    R0 = R0&R4;
    R1 = R1&R4;
    R0 = -R0;
    R1 = -R1;

.endif
    call_earlier 0xe9d832
    R0 = [SP+0x2c];
    R1 = [SP+0x28];
    call_earlier 0xe9d824
/* Preserve the exact two original filter calls. The first callee advances P0
   by five 32-bit reads from FF803B84, returning FF803B98 in P0. */
    R0.L = 0x3b84;
    R0.H = 0xff80;
    R1 = R0;
    R1 += 40;
    P1.L = 0x4ea8;
    P1.H = 0xffa0;
    CALL (P1);
    R0 = P0;
    R1 = R0;
    R1 += 40;
    P1.L = 0x4ea8;
    P1.H = 0xffa0;
    CALL (P1);
    JUMP .Lnextfilter;
.ifdef MASTER_CROSS_RETURN
    NOP; /* Keep the shared copy and checksum offsets stable. */
.endif
.Lcopy:
.ifdef MASTER_GATE
    CC = BITTST(R7, 0);
    IF !CC JUMP .Lnocopy;
.else
    CC = R7 == 0;
    IF CC JUMP .Lnocopy;
.endif
.ifdef MASTER_PRE_VOLUME
    /* JUMP.L E7FFB0, preserving RETS from the caller's CALL. */
    .org (0xe998-0xe648)
    .short 0xe2ff, 0x0b0c
    .org (0xe9a4-0xe648)
.else
    R2 = -256;
    R0 = R0&R2;
    R1 = R1&R2;
    [P1] = R0;
    [P1+8] = R1;
.endif
.Lnocopy:
    RTS;
/* Last data word before the original filter continuation. Both execution
   paths leave above via JUMP or RTS. The in-memory layout builder fills
   this word so the complete backed-up image retains its factory word sum. */
.org (0xe9a6-0xe648)
.global recording_image_sum
recording_image_sum:
    .short 0
.org (0xe9a8-0xe648)
.Lnextfilter:
.org (0xeb04-0xe648)
    IF !CC JUMP .Lframe (BP);
