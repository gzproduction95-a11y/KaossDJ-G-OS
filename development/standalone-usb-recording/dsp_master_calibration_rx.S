/* Append four samples to a caller-owned 96-frame calibration buffer.
   R0: factory input object after selection of the current DMA bank.
   R1: {u32 *samples, u32 frames_committed}. Only the sampler updates
   the counter until it reaches 96. The foreground then owns the window. */
.text
.align 2
.global dsp_collect_master_calibration
dsp_collect_master_calibration:
    P1 = R1;
    R3 = [P1 + 4];
    R2 = 96 (Z);
    CC = R3 < R2 (IU);
    IF !CC JUMP .Lcal_rx_done;
    R2 = 3;
    R2 = R3 & R2;
    CC = R2 == 0;
    IF !CC JUMP .Lcal_rx_done;

    P0 = R0;
.ifdef MASTER_CROSS_RETURN
    P2 = [P0];                 /* A return at SPORT0 +0/+8. */
    P0 = [P0 + 4];             /* A ADC at SPORT1 +4/+12. */
.else
    P0 = [P0 + 4];             /* SPORT1, whose ADC pair reaches MCU SSI2. */
.endif
    R2 = [P1];
    R0 = R3 << 4;
    R0 = R0 + R2;
    P1 = R0;
    R0 = 4;
.Lcal_rx_frame:
    R2 = [P0 + 4];             /* ADC L/R and post-MCU A return L/R. */
    [P1++] = R2;
    R2 = [P0 + 12];
    [P1++] = R2;
.ifdef MASTER_CROSS_RETURN
    R2 = [P2];
    [P1++] = R2;
    R2 = [P2 + 8];
    [P1++] = R2;
    P2 += 16;
.else
    R2 = [P0];
    [P1++] = R2;
    R2 = [P0 + 8];
    [P1++] = R2;
.endif
    P0 += 16;
    R0 += -1;
    CC = R0 == 0;
    IF !CC JUMP .Lcal_rx_frame;
    SSYNC;
    P1 = R1;
    R3 += 4;
    [P1 + 4] = R3;
.ifndef MASTER_CROSS_RETURN
    R0 = 4;
    RTS;
.endif
    /* R5 private entry. Caller reloads R0 and checks committed count only. */
.Lcal_rx_done:
    R0 = 0;
    RTS;
