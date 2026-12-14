/* Capture four frames from the two RX buffers selected by FFA09A6C.
   R0 = factory callback object, R1 = {u32 *base, u32 capacityFrames,
   u32 committedFrames}. A single producer owns the descriptor and storage.
   Each 32-byte frame contains ADC[0L,0R,1L,1R], returned[0L,0R,1L,1R].
   These are unshifted factory words including the low byte. All pointers
   must be aligned; caller provides disjoint, writable storage of the
   advertised size. R0 returns 4 or 0. R2/R3/P0/P1/P2/ASTAT are scratch.
   No stack use, system register writes, DMA changes, trim, or saturation. */
.text
.align 2
.global dsp_trace_rx4
dsp_trace_rx4:
    P1 = R1;
    R2 = [P1 + 4];
    R3 = [P1 + 8];
    CC = R3 <= R2 (IU);
    IF !CC JUMP .Lfull;
    R2 = R2 - R3;
    CC = R2 < 4 (IU);
    IF CC JUMP .Lfull;

    P0 = R0;
    P2 = [P0 + 4];              /* active SPORT1 RX */
    P0 = [P0];                  /* active SPORT0 RX */
    R2 = [P1];                  /* capture base */
    R0 = R3 << 5;
    R0 = R0 + R2;
    P1 = R0;
    R0 = 4;
.Lframe:
    R2 = [P0 + 4];
    [P1++] = R2;
    R2 = [P0 + 12];
    [P1++] = R2;
    R2 = [P2 + 4];
    [P1++] = R2;
    R2 = [P2 + 12];
    [P1++] = R2;
    R2 = [P0];
    [P1++] = R2;
    R2 = [P0 + 8];
    [P1++] = R2;
    R2 = [P2];
    [P1++] = R2;
    R2 = [P2 + 8];
    [P1++] = R2;
    P0 += 16;
    P2 += 16;
    R0 += -1;
    CC = R0 == 0;
    IF !CC JUMP .Lframe;
    SSYNC;
    P0 = R1;
    R3 += 4;
    [P0 + 8] = R3;
    R0 = 4;
    RTS;
.Lfull:
    R0 = 0;
    RTS;
