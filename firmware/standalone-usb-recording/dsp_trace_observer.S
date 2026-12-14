/* Offline overlay at DSP 0xE9E7C6. Original Standalone lazy initializers
   occupied 256 bytes here. Each of their 11 getters returns a constant. */
.text
.align 2
.Lstart:
    P0 = P4;
    P0 += 8;
    P1.L = 0xe7f0;
    P1.H = 0x00e9;
    R1 = 1;
    R2 = 11;
.Lnext:
    R0 = [P0];
    CC = R0 == 0;
    R3 = W[P1++] (Z);
    IF !CC JUMP .Lready (BP);
    [P0] = R1;
    R3.H = 0xff80;
    [P0 + 0x34] = R3;
.Lready:
    P0 += 4;
    R2 += -1;
    CC = R2 == 0;
    IF !CC JUMP .Lnext (BP);
    JUMP .Lcontinue;
.org 0x2a
    /* Low 16 bits of the original getter return values in call order. */
    .short 0x2bc8, 0x2bd8, 0x2ca8, 0x2cb8, 0x2db0, 0x2dc0
    .short 0x3a84, 0x3a9c, 0x3a8c, 0x3aa4, 0x0aa0
.org 0x40
.global dsp_trace_before_input
dsp_trace_before_input:
    P0.L = 0xe8a0;
    P0.H = 0x00e9;
    R1 = [P0];
    CC = R1 == 0;
    IF CC JUMP .Linput (BP);
    [--SP] = RETS;
    [--SP] = R0;
    CALL .Lsample;
    R0 = [SP++];
    RETS = [SP++];
.Linput:
    /* JUMP.S to E9E792. The constant difference leaves no linker relocation. */
    .short (0x2000 | (((.Lstart - .Linput - 0x34) / 2) & 0xfff))
.Lsample:
.include "dsp_trace_rx.S"
.org 0xda
    /* 0xE9E8A0..BF: one entire aligned 32-byte line, disjoint from code. */
.global dsp_trace_descriptor_pointer
dsp_trace_descriptor_pointer:
    .space 32, 0
.org 0x100
.Lcontinue:
