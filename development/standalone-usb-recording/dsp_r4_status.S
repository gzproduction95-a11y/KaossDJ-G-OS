/* No ready reply. P1 addresses the autocal state. Return only the first
   five diagnostic frames so the final near-timeout poll cannot tear one. */
.text
    R0 = [P1+32];
    R1 = 5;
    CC = R0 < R1 (IU);
    IF !CC JUMP .Lquiet;
    R0 += 1;
    [P1+32] = R0;
    R3 = [P1+24];
    BITSET(R3,6);
    R0 = [P1+28];
    P1.L = R4_REPLY_LO;
    P1.H = 0xe7;
    JUMP (P1);
.Lquiet:
    RTS;
