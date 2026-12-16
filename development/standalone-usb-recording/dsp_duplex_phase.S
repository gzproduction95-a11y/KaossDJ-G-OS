/* Private MCU UART event for a one-shot transport phase reset.
   The St Tremolo algorithm is the only consumer of this event. */
.text
R3 = 6;
CC = R1 == R3;
IF !CC JUMP session;
R3 = 0x78 (X);
CC = R2 == R3;
IF !CC JUMP session;
P1.L = 0x3db0;
P1.H = 0xff80;
R3 = B[P1] (Z);
CC = R3 == 1;
IF !CC JUMP session;
R0 = [SP+12];
R3 = 0x51 (X);
CC = R0 == R3;
R1 = CC;
P1.L = 0xf470;
P1.H = 0xe7;
[P1] = R1;
RTS;
session:
P1.L = 0xfc00;
P1.H = 0xe7;
JUMP (P1);

.org 0x40
P1.L = 0xf470;
P1.H = 0xe7;
R1 = [P1];
CC = R1 == 0;
IF CC JUMP tremolo;
R1 = 0;
[P1] = R1;
P1 = R0;
P1 = [P1+4];
[P1+16] = R1;
tremolo:
/* Replay the exact prologue displaced by the absolute jump. */
LINK 0x1c;
[--SP] = (R7:5,P5:3);
P5 = R0;
SP += -12;
P1.L = 0x425e;
P1.H = 0xffa0;
JUMP (P1);
