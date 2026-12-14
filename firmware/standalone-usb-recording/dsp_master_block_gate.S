.text
/* Offline candidate for the original Standalone CALL at E9EB62. The board
   session supplies the first token and temporarily holds a known A gain.
   The native dry return stays in use while the history fills. R0 is the
   native audio object.
   Process the bank already selected by the native DMA routine without writing
   to it, then enter the original input routine with its original argument. */
.global validate_master_return_block
validate_master_return_block:
    P2.L = 0xe918;
    P2.H = 0xe9;
    P2 = [P2];
    CC = P2 == 0;
    IF CC JUMP .Linput;
    R1 = [P2+24];
    CC = R1 == 0;
    IF CC JUMP .Ltoken;
    R1 += -1;
    [P2+24] = R1;
    JUMP .Linput;
.Ltoken:
    R1 = [P2+12];
    CC = BITTST(R1, 3);
    IF CC JUMP .Lrollback;
    R1 = [P2+16];
    CC = R1 == 0;
    IF CC JUMP .Linput;

.ifdef MASTER_STREAM_MARKER
    /* Keep the approved start seed until shutdown. The framer owns cursor
       and replay protection, and writes the gain only for checked frames. */
    [P2+56] = R1;
.ifdef MASTER_EARLY_DRY
    /* Calibrated history is full. Keep Deck A from the same dry samples
       even before the marker fits across two SPORT banks. */
    R2 = [P2+12];
    CC = R2 == 0;
    IF !CC JUMP .Lstream_decode;
    R2 = 2;
    [P2+12] = R2;
.Lstream_decode:
.endif
    [--SP] = RETS;
    [--SP] = R0;
    P0 = R0;
    R0 = [P0];
    R1 = P2;
    R1 += 32;
    P1.L = MASTER_FRAMER_LO;
.ifdef MASTER_RELEASE_FRAMER
    P1.H = 0xe7;
.else
    P1.H = 0x56;
.endif
    CALL (P1);
    CC = R0 == 0;
    R0 = [SP++];
    RETS = [SP++];
    IF CC JUMP .Linput;
    R1 = [P2+52];
    [P2+20] = R1;
    R1 = [P2+12];
    CC = BITTST(R1,0);
    IF CC JUMP .Lstream_follow;
    R1 = 3;
    JUMP .Lstream_publish;
.Lstream_follow:
    R1 = 7;
.Lstream_publish:
    [P2+12] = R1;
    JUMP .Linput;
.else
    [--SP] = (R7:4);
    R7 = [P2+12];
.ifndef MASTER_REARM
    BITSET(R7, 1);          /* Rebuild A even if the peer is still sending dry. */
    [P2+12] = R7;
.endif
    P0 = R0;
.ifdef MASTER_CROSS_RETURN
    P0 = [P0];              /* A returns on SPORT0, independent of ADC port. */
.else
    P0 = [P0+4];            /* Four frames, A return at +0/+8 of each frame. */
.endif
    R4 = [P0];
    R4 >>>= 8;
    R2 = R4.L (X);
    CC = R2 == R4;
    IF !CC JUMP .Lmiss;

    R5 = 4;
    R6 = 0;
.Leach:
    R2 = [P0];
    R3 = R2 >>> 8;
    CC = R3 == R4;
    IF !CC JUMP .Lmiss;
    R2 = [P0+8];
    P0 += 16;
    R3 = R2 >> 8;
    R3 = R3.L (Z);
    R2 >>= 24;
    R1 = R2 << 8;
    R1 = R1 | R2;
    R3 = R3 ^ R1;
    R1 = 255 (Z);
    R3 = R3 ^ R1;
    R3 = R3.L (X);
    CC = R3 == R4;
    IF !CC JUMP .Lmiss;
    /* Bind the gain to each token byte without using converter padding bits. */
    R6 <<= 8;
    R6 = R6 | R2;
    R5 += -1;
    CC = R5 == 0;
    IF !CC JUMP .Leach;
    R1 = -1;
    CC = R6 == R1;
    IF CC JUMP .Lmiss;
    R1 = [P2+16];
    CC = BITTST(R7, 0);
    IF !CC JUMP .Lseed;
    CC = R6 < R1 (IU);
    IF CC JUMP .Lmiss;
    R2 = R6 - R1;
    R3 = 64 (Z);
    CC = R2 < R3 (IU);
    IF !CC JUMP .Lmiss;
    BITSET(R7, 2);          /* Lost blocks within the forward window need no clock agreement. */
    JUMP .Laccept;
.Lseed:
    CC = R6 == R1;
    IF !CC JUMP .Lmiss;     /* Require the exact authorized first token. */
.Laccept:
    [P2+20] = R4;
.ifdef MASTER_REARM
    BITSET(R7, 1);          /* Until a marker admits the session, keep native dry. */
.endif
    BITSET(R7, 0);          /* First valid block enables the Master copy. */
    [P2+12] = R7;
    R6 += 1;
    R2 = -1;
    CC = R6 == R2;
    IF !CC JUMP .Lstore;
    R6 = 0;                /* Both all-one and zero tokens are reserved. */
.Lstore:
    [P2+16] = R6;
.Lmiss:
    /* A damaged/replayed block leaves the agreed initial or last valid gain
       in use. Returning to native dry requires a coordinated mode change. */
    (R7:4) = [SP++];
    JUMP .Linput;
.endif
.Lrollback:
    R1 = [P2+28];
    R2 = 8;
    CC = R2 <= R1 (IU);
    IF !CC JUMP .Linput;
    R1 = 0;
    [P2+16] = R1;
    R1 = 32;               /* Eight verified frames. Native dry is in use again. */
    [P2+12] = R1;
.Linput:
    P1.L = 0xe792;
    P1.H = 0xe9;
    JUMP (P1);


.ifdef MASTER_RELEASE_FRAMER
.org (0xe7ff90-0xe7ff08)
    /* Keep the bounded startup status. The short-fit summary is omitted. */
    R0 = [P3+8];
    R0 <<= 24;
    R1.L = 0xfe00;
    R1.H = 0xff;
    R0 = R0 | R1;
    [P3+28] = R0;
    R0 = [P3+16];
    R0 += 3;
    [P3+24] = R0;
    RTS;
.endif

.ifdef MASTER_PRE_VOLUME
.org (0xe7ffb0-0xe7ff08)
    /* P4 just consumed the unscaled stereo frame, after DSP mixing and FX.
       Leave P0 (SPORT offset), P1, and all loop state as the caller expects. */
    P2 = P4;
    P2 += -8;
    R0 = [P2++];
    R1 = [P2];
    R2 = -256;
    R0 = R0 & R2;
    R1 = R1 & R2;
    [P1] = R0;
    [P1+8] = R1;
    RTS;
.endif
