/* Blackfin offline reference kernel. R0 is signed ADC PCM24, R1 signed Q13.
   Return signed, right-justified PCM24, matching the upper 24 bits of the
   stock TM4C transmitted word. A caller handles wire unpacking and polarity. */
.text
.align 2
.global dsp_reconstruct_pcm24
dsp_reconstruct_pcm24:
    [--SP] = (R7:4);
    R2 = R0 ^ R1;
    R0 = ABS R0;
    R1 = ABS R1;

    /* Unsigned 24 by 16 product, using two exactly representable limbs. */
    R4 = R0.L (Z);
    R4 *= R1;
    R5 = R0 >> 16;
    R5 *= R1;
    R7 = R5 << 16;
    R6 = R4 + R7;
    CC = R6 < R4 (IU);
    R4 = R6;
    R6 = CC;
    R7 = R5 >> 16;
    R7 = R7 + R6;              /* R7:R4 = magnitude before float rounding. */

    /* Round the exact product to a 24-bit binary32 significand, including
       halfway-to-even cases and carries across the low 32-bit word. */
    R5 = R7 << 8;
    R3 = R4 >> 24;
    R5 = R5 | R3;
    CC = R5 == 0;
    IF CC JUMP .Lrounded;
    R5.L = SIGNBITS R5;
    R5 = R5.L (Z);
    R3 = 31;
    R5 = R3 - R5;               /* count low bits to discard */
    R1 = 1;
    R3 = -R5;
    R6 = LSHIFT R4 BY R3.L;
    R6 = R6 & R1;               /* tie bit */
    R3 = LSHIFT R1 BY R5.L;     /* 1 << discarded bits */
    R1 = R3 >> 1;
    R1 += -1;
    R1 = R1 + R6;
    R6 = R4 + R1;
    CC = R6 < R4 (IU);
    R1 = CC;
    R7 = R7 + R1;
    R3 = -R3;
    R4 = R6 & R3;

.Lrounded:
    R3 = 16;                    /* magnitude 2^36 maps to 2^31 */
    CC = R7 < R3 (IU);
    IF !CC JUMP .Lclip;
    R7 <<= 27;
    R4 >>= 5;                   /* truncation toward zero on the magnitude */
    R0 = R4 | R7;
    CC = R2 < 0;
    R1 = -R0;
    IF CC R0 = R1;
    R0 >>>= 8;
    JUMP .Ldone;
.Lclip:
    R0.L = 0xffff;
    R0.H = 0x007f;
    R1.L = 0x0000;
    R1.H = 0xff80;
    CC = R2 < 0;
    IF CC R0 = R1;
.Ldone:
    (R7:4) = [SP++];
    RTS;
