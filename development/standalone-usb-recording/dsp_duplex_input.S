/* Loaded immediately after the R9 trace, in the reserved DSP heap gap.
   The input routine has already maintained the analog-A history. P0 is
   the current A return frame and P3 is its byte offset within the bank. */
.text
P1 = [SP++];
CC = BITTST(R0,0);
IF !CC JUMP analog;
CC = BITTST(R0,3);
IF CC JUMP analog;
[--SP] = (R7:4,P5:4);
R4 = P0;
R5 = P3;
R4 = R4 - R5;
P4 = R4;
R6 = [P4];
R6 >>= 8;
R7 = 3;
R5 = 4;
each:
R1 = [P4];
R4 = [P4+8];
R1 >>= 8;
R4 >>= 8;
R4 = R4 ^ R1;
R4 = R4 & R7;
CC = R4 == R7;
IF !CC JUMP reject;
R4 = R1 ^ R6;
R4 = R4 & R7;
CC = R4 == 0;
IF !CC JUMP reject;
R6 += 1;
P4 += 16;
R5 += -1;
CC = R5 == 0;
IF !CC JUMP each;
(R7:4,P5:4) = [SP++];
R1 = [P0];
R2 = [P0+8];
R0 = -1024 (X);
R1 = R1 & R0;
R2 = R2 & R0;
RTS;
reject:
(R7:4,P5:4) = [SP++];
analog:
CC = BITTST(R0,1);
IF !CC JUMP dry;
.short 0xdead, 1
dry:
.short 0xdead, 2
