.text
/* Test harness. Only the drum source, sample capture and timed pad
   release live here. FFA03276 processes each frame in the factory FX graph. */
render:
 LINK 0x0;
 [--SP] = (R7:4,P5:3);
 SP += -12;
 P0.L = 0x2000;
 P0.H = 0x0005;
 R7 = [P0];
 R6 = 0;
 P3.L = 0;
 P3.H = 0x0010;
 P4.L = 0;
 P4.H = 0x0400;
 P5.L = 0x0908;
 P5.H = 0xff80;
tick:
 P0.L = 0x2000;
 P0.H = 0x0005;
 R0 = [P0 + 4];
 CC = R6 == R0;
 IF !CC JUMP input;
 R0 = [P0 + 8];
 R1 = [P0 + 12];
 R2 = 0;
 /* Inject a genuine pad-up at ADE58E and record the resulting command
    before the original audio graph advances to its next sample. */
 P1.L = 0xe58e;
 P1.H = 0xad;
 CALL (P1);
 P0.L = 0x1f10;
 P0.H = 0xff80;
 R0 = [P0];
 P0.L = 0x2010;
 P0.H = 0x0005;
 [P0] = R0;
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
 CALL (P1);
 R0 = [P5 + 16];
 [P4++] = R0;
 R0 = [P5 + 20];
 [P4++] = R0;
 R6 += 1;
 R7 += -1;
 CC = R7 == 0;
 IF !CC JUMP tick;
 P1.L = 0;
 P1.H = 0x0400;
 P0.L = 0x2000;
 P0.H = 0x0005;
 R0 = [P0];
 R0 <<= 3;
 P0 = R0;
 LSETUP(dump,emit) LC0 = P0;
dump:
 R0 = B[P1++] (Z);
emit:
 /* The simulator's OUTC instruction writes one captured byte to stdout. */
 .short 0xf880;
 SP += 12;
 (R7:4,P5:3) = [SP++];
 UNLINK;
 RTS;
