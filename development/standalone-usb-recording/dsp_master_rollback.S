.text
/* R1/R2 are the reconstructed pair, P0 is the live return frame, and P2
   holds the active object. Only the top 24 bits affect the factory mixer. */
.global verify_master_dry
verify_master_dry:
    R0 = [P2+12];
    CC = BITTST(R0, 4);
    IF !CC JUMP .Ldone;
    R3 = [P0];
    R0 = -256;
    R3 = R3 & R0;
    CC = R3 == R1;
    IF !CC JUMP .Lbad;
    R3 = [P0+8];
    R3 = R3 & R0;
    CC = R3 == R2;
    IF !CC JUMP .Lbad;
    R0 = [P2+28];
    R0 += 1;
    JUMP .Lsave;
.Lbad:
    R0 = 0;
.Lsave:
    [P2+28] = R0;
.Ldone:
    RTS;

.ifdef MASTER_REARM
.org 0x28
.else
.org 0x30
.endif
/* A valid framed UART command supplies the seed in R4 and pinned gain in
   R5. 126 stops the Master copy, 127 authorizes dry verification. Duplicate
   commands leave the current phase and pinned gain intact. */
.global request_master_rollback
request_master_rollback:
    R2 = [P0+20];
    CC = R4 == R2;
    IF !CC JUMP .Lrefuse;
    P2.L = 0xe918;
    P2.H = 0xe9;
    P2 = [P2];
    CC = P2 == 0;
    IF CC JUMP .Lrefuse;
    R3 = [P2+12];
    R2 = 126 (Z);
    CC = R0 == R2;
    IF !CC JUMP .Lverify;
.ifdef MASTER_REARM
    CC = BITTST(R3, 3);    /* A stop already in progress keeps its pinned gain. */
.else
    R2 = 7;
    CC = R2 < R3 (IU);
.endif
    IF CC JUMP .Lrefuse;
.ifdef MASTER_REARM
    CC = BITTST(R3, 5);    /* Allow a stop before the first marker, too. */
    IF CC JUMP .Lrefuse;
.else
    CC = BITTST(R3, 1);
    IF !CC JUMP .Lrefuse;
.endif
    R3 = 10;
    CLI R0;
    [P2+20] = R5;
    [P2+12] = R3;
    STI R0;
    RTS;
.Lverify:
.ifdef MASTER_REARM
    CC = BITTST(R3, 3);    /* Both 10 and 26 safely accept a dry retry. */
.else
    R2 = 10;
    CC = R3 == R2;
.endif
    IF !CC JUMP .Lrefuse;
    R3 = [P2+20];
    CC = R3 == R5;
    IF !CC JUMP .Lrefuse;
    R3 = 26;
    [P2+12] = R3;
.Lrefuse:
    RTS;
