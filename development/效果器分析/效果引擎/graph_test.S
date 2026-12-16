/* Run the factory audio graph and dump either the master stereo samples
   or the ordered stereo input and output words for each of its five slots. */
.text
render_graph:
 LINK 0;
 [--SP] = (R7:4,P5:3);
 SP += -20;
 R0 = SYSCFG;
 BITSET (R0, 1);
 SYSCFG = R0;
 P0.L = 0x2000;
 P0.H = 5;
 R7 = [P0];
 R6 = 0;
 P3.L = 0;
 P3.H = 0x10;
 P4.L = 0;
 P4.H = 0x0400;
 P5.L = 0x0908;
 P5.H = 0xff80;
frame:
 P0.L = 0x2000;
 P0.H = 5;
 R0 = [P0 + 4];
 CC = R6 == R0;
 IF !CC JUMP input;
 R0 = [P0 + 8];
 R1 = [P0 + 12];
 R2 = [P0 + 24];  /* Touch pressure for the scheduled event, zero on release. */
 P1.L = 0xe58e;
 P1.H = 0xad;
 CALL (P1);
input:
 R0 = [P3++];
 R1 = [P3++];
 [P5] = R0;
 [P5 + 4] = R1;
 R0.L = 0x0720;
 R0.H = 0xff80;
 R1.L = 0x00e8;
 R1.H = 0xff90;
 P1.L = 0x3276;
 P1.H = 0xffa0;
 R2 = CYCLES;
 [SP + 12] = R2;
 CALL (P1);
 R0 = CYCLES;
 R1 = [SP + 12];
 R0 = R0 - R1;
 P0.L = 0x2014;
 P0.H = 5;
 R1 = [P0];
 R0 = MAX(R1,R0);
 [P0] = R0;
 R0 = [P5 + 16];
 [P4++] = R0;
 R0 = [P5 + 20];
 [P4++] = R0;
 P0.L = 0x2000;
 P0.H = 5;
 R0 = [P0 + 16];
 CC = R0 == 0;
 IF CC JUMP advance;
 P1 = P5;
 P1 += 0x30;
 P2 = 5 (X);
 LSETUP(slot_in,slot_out) LC0 = P2;
slot_in:
 R0 = [P1++];
 [P4++] = R0;
 R0 = [P1++];
 [P4++] = R0;
 R0 = [P1++];
 [P4++] = R0;
 R0 = [P1++];
 [P4++] = R0;
slot_out:
 P1 += 0x20;
advance:
 R6 += 1;
 R7 += -1;
 CC = R7 == 0;
 IF !CC JUMP frame;
 P1.L = 0;
 P1.H = 0x0400;
 R0 = P4;
 R1 = P1;
 R0 = R0 - R1;
 P0 = R0;
 LSETUP(dump,emit) LC0 = P0;
dump:
 R0 = B[P1++] (Z);
emit:
 .short 0xf880;
 SP += 20;
 (R7:4,P5:3) = [SP++];
 UNLINK;
 RTS;
