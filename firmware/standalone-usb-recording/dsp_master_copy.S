/* Offline block-end experiment. R0 = Standalone callback object.
   Copy post-Master into SPORT1 primary. Keep SPORT0 and SPORT1 secondary. */
.text
.global dsp_master_copy
dsp_master_copy:
    P0 = R0;
    P1 = [P0 + 12];
    P0.L = 0x0060;
    P0.H = 0xff90;
    R2 = -256 (X);
    .rept 4
    R1 = [P0++];
    R1 = R1 & R2;
    [P1] = R1;
    R1 = [P0++];
    R1 = R1 & R2;
    [P1 + 8] = R1;
    P1 += 16;
    .endr
    /* Inlined after the factory output block by the CPU test harness. */
