/* Emulator-only integration fixture. The flag and code live in test RAM. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.balign 4
.thumb_func
bridge_gain_fixture:
    ldr     r0, =0x2000645c     /* Explicit test handshake, zero by default. */
    ldrb    r0, [r0]
    cmp     r0, #1
    bne     stock_local
    ldr     r0, =0x20000e70     /* Factory UI mode, zero in Standalone. */
    ldrb    r0, [r0]
    cbnz    r0, stock_local
    ldr     r0, =0x20001d4c     /* Four frames of A L/R and B L/R. */
    mov.w   r1, #0x200000      /* 8192 in 24-bit PCM, left aligned. */
    movs    r2, #4
1:
    str     r1, [r0]
    str     r1, [r0, #4]
    adds    r0, #16
    subs    r2, #1
    bne     1b
stock_local:
    ldr     r0, =0x8101
    bx      r0
.ltorg
