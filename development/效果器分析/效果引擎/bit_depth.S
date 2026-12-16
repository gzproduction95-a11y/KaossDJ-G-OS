/* Original KAOSS DJ FX slot callback. The work object holds stereo I/O,
   private sample state and parameter state at offsets 0, 4 and 8. */
.text
.org 0
process_bit_depth:
 P0 = R0;
 P1 = [P0 + 8];
 P0 = [P0];
 R2 = [P1];
 R3 = 1;
 R3 = LSHIFT R3 BY R2.L;
 R3 += -1;
 R0 = [P0];
 R1 = R0 + R3 (S);
 CC = R0 < 0;
 IF CC R0 = R1;
 R2 = -R2;
 R0 = ASHIFT R0 BY R2.L;
 R2 = -R2;
 R0 = LSHIFT R0 BY R2.L;
 [P0 + 8] = R0;
 R0 = [P0 + 4];
 R1 = R0 + R3 (S);
 CC = R0 < 0;
 IF CC R0 = R1;
 R2 = -R2;
 R0 = ASHIFT R0 BY R2.L;
 R2 = -R2;
 R0 = LSHIFT R0 BY R2.L;
 [P0 + 12] = R0;
 RTS;

.org 0x60
initialize_bit_depth:
 P0 = R0;
 P1 = [P0 + 8];
 R0 = 8;
 [P1] = R0;
 RTS;

.org 0x80
set_bit_depth:
 P1 = R1;
 P0 = R0;
 P0 = [P0 + 8];
 R0 = W[P1] (Z);
 R1 = 128 (X);
 R0 = R0 + R1;
 R0 >>= 8;
 R1 = 4;
 R0 = MAX(R0,R1);
 R1 = 24;
 R0 = MIN(R0,R1);
 R1 = 32 (X);
 R1 = R1 - R0;
 [P0] = R1;
 RTS;
