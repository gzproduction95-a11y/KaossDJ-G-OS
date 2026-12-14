/* UART foreground observer for one bounded, acknowledged SysEx frame.
   The original MIDI parser receives every byte after this observation.
   The host validates the fragment sequence, packet check and record CRC. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
trace_uart_resident:
    push    {r0-r2,r4-r6,lr}
    ldr     r4, =TRACE_CONTEXT
    ldr     r3, [r4]
    cmp     r3, #1
    bne     .Lstock
    ldr     r3, =0x20000e70
    ldrb    r3, [r3]
    cbnz    r3, .Lstock
    ldr     r4, =TRACE_MAILBOX
    ldr     r0, [r4,#4]
    ldr     r3, [r4,#8]
    cmp     r0, r3
    bne     .Lstock
    cmp     r1, #0xf8
    bhs     .Lstock
    ldr     r2, [r4,#32]
    adds    r5, r4, #36
    cmp     r1, #0xf0
    beq     .Lstart
    cbz     r2, .Lstock
    cmp     r2, #38
    bhi     .Lclear
    cmp     r1, #0xf7
    beq     .Lend
    cmp     r1, #128
    bhs     .Lclear
    strb    r1, [r5,r2]
    adds    r2, #1
    cmp     r2, #11
    bne     .Lsave
    ldmia   r5!, {r1,r3,r6}
    ldr     r5, =0x782142f0
    cmp     r1, r5
    bne     .Lclear
    ldr     r5, =0x4b7f727f
    cmp     r3, r5
    bne     .Lclear
    lsls    r6, #8
    ldr     r5, =0x01014400
    cmp     r6, r5
    bne     .Lclear
    b       .Lsave
.Lstart:
    strb    r1, [r5]
    movs    r2, #1
    b       .Lsave
.Lend:
    cmp     r2, #24
    blo     .Lclear
    strb    r1, [r5,r2]
    adds    r2, #1
    str     r2, [r4,#12]
    dmb
    adds    r0, #1
    str     r0, [r4,#4]
.Lclear:
    movs    r2, #0
.Lsave:
    str     r2, [r4,#32]
.Lstock:
    pop.w   {r0-r2,r4-r6,lr}
    ldr     pc, =0xb6b9
.ltorg
