/* Foreground check of a frozen 96-frame factory Standalone window.
   Each frame is the A ADC L/R followed by the A return L/R, all in
   native 32-bit SPORT format. R0 is the frame pointer and R1 a signed
   Q13 gain. Return the unique round-trip delay (0..64), or -1. */
.text
.align 2
.global dsp_calibrate_master_delay
dsp_calibrate_master_delay:
    [--SP] = RETS;
    [--SP] = (R7:4, P5:3);
    R7 = -1;
    R4 = R1.L (X);
    CC = R4 == R1;
    IF !CC JUMP .Lcal_reject;
    CC = R4 == 0;
    IF CC JUMP .Lcal_reject;
    P3 = R0;
    R3 = 1024 (Z);
    P5 = R3;
    P5 = P3 + P5;

    /* Both channels must vary by more than two 24-bit units. Quiet ADC
       noise can serve as a witness, while digital zero cannot arm a route. */
    R0 = [P5 + 8];
    R0 >>>= 8;
    R1 = [P5 + 12];
    R1 >>>= 8;
    R6 = 32;
    R2 = 0;
    P4 = P5;
.Lcal_variation:
    R3 = [P4 + 8];
    R3 >>>= 8;
    R3 = R3 - R0;
    R3 = ABS R3;
    R5 = 2 (Z);
    CC = R5 < R3 (IU);
    IF !CC JUMP .Lcal_right;
    BITSET(R2, 0);
.Lcal_right:
    R3 = [P4 + 12];
    R3 >>>= 8;
    R3 = R3 - R1;
    R3 = ABS R3;
    CC = R5 < R3 (IU);
    IF !CC JUMP .Lcal_variation_next;
    BITSET(R2, 1);
.Lcal_variation_next:
    P4 += 16;
    R6 += -1;
    CC = R6 == 0;
    IF !CC JUMP .Lcal_variation;
    CC = R2 == 3;
    IF !CC JUMP .Lcal_reject;

    R5 = 64;
.Lcal_delay:
    R0 = 64;
    R0 = R0 - R5;
    R0 <<= 4;
    P4 = R0;
    P4 = P3 + P4;
    R3 = 1024 (Z);
    P5 = R3;
    P5 = P3 + P5;
    R6 = 32;
.Lcal_compare:
    R0 = [P4];
    R0 >>>= 8;
    R1 = R4;
    CALL .Lcal_pcm;
    R1 = [P5 + 8];
    R1 >>>= 8;
    CC = R0 == R1;
    IF !CC JUMP .Lcal_next_delay;
    R0 = [P4 + 4];
    R0 >>>= 8;
    R1 = R4;
    CALL .Lcal_pcm;
    R1 = [P5 + 12];
    R1 >>>= 8;
    CC = R0 == R1;
    IF !CC JUMP .Lcal_next_delay;
    P4 += 16;
    P5 += 16;
    R6 += -1;
    CC = R6 == 0;
    IF !CC JUMP .Lcal_compare;
    CC = R7 < 0;
    IF !CC JUMP .Lcal_reject;
    R7 = R5;
.Lcal_next_delay:
    R5 += -1;
    CC = R5 < 0;
    IF !CC JUMP .Lcal_delay;
    R0 = R7;
    JUMP .Lcal_done;
.Lcal_reject:
    R0 = -1;
.Lcal_done:
    (R7:4, P5:3) = [SP++];
    RETS = [SP++];
    RTS;

.align 2
.Lcal_pcm:
.include "dsp_gain_reconstruction.S"
