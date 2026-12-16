.text
/* from 0xFFA03334. Calculate the second input and finish the first write
   with the same multipliers as stock, then skip lanes 3-5. */
A1 = R5.H * R2.L (M), A0 = R5.H * R2.H || R2 = [P1++] || R6 = [I0++];
A1 += R6.H * R2.L (M), A0 += R6.H * R2.H || R2 = [P2++] || R7 = [I0++];
A1 += R7.H * R2.L (M), A0 += R7.H * R2.H || [P3++] = R0;
A1 = A1 >>> 15 || [P3++] = R1;
R0 = (A0 += A1) || R3 = [P0++];
A1 = R5.H * R3.L (M), A0 = R5.H * R3.H || R3 = [P1++];
A1 += R6.H * R3.L (M), A0 += R6.H * R3.H || R3 = [P2++];
A1 += R7.H * R3.L (M), A0 += R7.H * R3.H || P3 = [P5++];
A1 = A1 >>> 15;
R1 = (A0 += A1);
[P3++] = R0;
[P3++] = R1;
P5 += 48;
P4 = B0;
P4 += 60;
I0 = P4;
R2 = [P5++];
R3 = [P5++];
JUMP.S input_done;
.org 0x33e8-0x3334
input_done:

.org 0x3444-0x3334
P5 += 24;
JUMP.S callbacks_done;
.org 0x3456-0x3334
callbacks_done:

/* Both returns have been scaled. Preserve the stereo accumulation
   order for their sends and advance over three zero contributions. */
.org 0x3536-0x3334
[FP-24] = R3;
P5 += 8;
P4 = B0;
P4 += 60; P4 += 20;
I0 = P4;
R0 = [FP-12];
R2 = [I0++];
A1 = R2.H * R0.L (M), A0 = R2.H * R0.H || R0 = [FP-20] || R2 = [I0++];
A1 += R2.H * R0.L (M), A0 += R2.H * R0.H;
A1 = A1 >>> 15;
P4 += 20;
I0 = P4;
R0 = (A0 += A1) || R1 = [FP-16] || R3 = [I0++];
A1 = R3.H * R1.L (M), A0 = R3.H * R1.H || R1 = [FP-24] || R3 = [I0++];
A1 += R3.H * R1.L (M), A0 += R3.H * R1.H;
A1 = A1 >>> 15;
P4 += 20;
I0 = P4;
R1 = (A0 += A1);
JUMP.S sends_done;
.org 0x3616-0x3334
sends_done:
