/* Foreground UART byte hook. The original 1.06 MIDI parser receives every
   byte. Caller-owned state is seed, flags, filled length, rolling prefix,
   and a 24-byte staging buffer. A zero seed disarms this observer. */
.syntax unified
.cpu cortex-m4
.thumb
.text
#include "master_session_state.inc"
.thumb_func
master_session_rx:
    push    {r0-r6,lr}
    ldr     r4, =SESSION_CONTEXT
    ldr     r3, [r4, #SESSION_SEED]
    cbz     r3, .Loriginal_uart
    ldr     r3, =0x20000e70
    ldrb    r3, [r3]
    cbnz    r3, .Loriginal_uart
    cmp     r1, #0xf8
    bhs     .Loriginal_uart
    ldr     r3, [r4, #SESSION_PREFIX]
    lsls    r5, r3, #8
    orrs    r5, r1
    uxth    r5, r5
    str     r5, [r4, #SESSION_PREFIX]
    movw    r5, #0xb672
    cmp     r3, r5
    bne     .Lappend_ack
    cmp     r1, #0x4d
    bne     .Lappend_ack
    ldr     r3, =0x004d72b6
    str     r3, [r4, #SESSION_RX_BUFFER]
    movs    r3, #3
    str     r3, [r4, #SESSION_FILL]
    b       .Loriginal_uart
.Lappend_ack:
    ldr     r3, [r4, #SESSION_FILL]
    cbz     r3, .Loriginal_uart
    add     r0, r4, #SESSION_RX_BUFFER
    strb    r1, [r0, r3]
    adds    r3, #1
    cmp     r3, #24
    beq     .Lcheck_ack
    str     r3, [r4, #SESSION_FILL]
    b       .Loriginal_uart
.Lcheck_ack:
    movs    r1, #0
    str     r1, [r4, #SESSION_FILL]
    movs    r1, #24
    ldr     r2, [r4, #SESSION_SEED]
    ldr     r3, [r4, #SESSION_FLAGS]
    bl      .Lmaster_session_ack
    cbz     r0, .Loriginal_uart
    cmp     r0, #10
    blo     .Lpublish_ack
    ldr     r3, [r4, #SESSION_STOPPING]
    cbz     r3, .Loriginal_uart
    cmp     r0, #26
    blo     .Lpublish_ack
    cmp     r3, #2
    bne     .Loriginal_uart
.Lpublish_ack:
    str     r0, [r4, #SESSION_FLAGS]
.Loriginal_uart:
    pop.w   {r0-r6,lr}
    ldr     pc, =0xb6b9
.ltorg

#include "master_session_ack.S"
