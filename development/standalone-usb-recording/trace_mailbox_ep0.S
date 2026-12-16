/* Offline Cortex-M4 transport. Its caller supplies scratch space, the UART
 * observer mailbox, and the original request handler for this profile.
 * D4 reads one immutable frame. D5 releases only the specified generation. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
trace_setup:
    ldr     r0, =0x20002698
    ldrb    r1, [r0]
    cmp     r1, #0xc0
    bne     .Lnext
    ldrb    r1, [r0, #1]
    cmp     r1, #0xd4
    beq     .Lmode
    cmp     r1, #0xd5
    bne     .Lnext
.Lmode:
    ldr     r2, =0x20002b28
    ldrb    r2, [r2]
    tst     r2, #8
    bne     .Lnext
    ldr     r2, =0x20000e70
    ldrb    r2, [r2]
    cmp     r2, #0
    bne     .Lnext
#ifdef TRACE_CONTEXT
    ldr     r2, =TRACE_CONTEXT
    ldr     r3, [r2]
    cmp     r3, #1
#else
    ldr     r2, =TRACE_MAILBOX
    ldr     r3, [r2]
    ldr     r12, =0x4b445258
    cmp     r3, r12
#endif
    bne     .Lnext
#ifdef TRACE_CONTEXT
    ldr     r2, =TRACE_MAILBOX
#endif
    ldr     r3, =0x20004338
    ldrb    r3, [r3]
    cmp     r3, #1
    bne     .Lstall
    ldrh    r3, [r0, #6]
    cmp     r1, #0xd5
    beq     .Lack
    cmp     r3, #47
    bne     .Lstall
    ldrh    r1, [r0, #2]
    ldrh    r3, [r0, #4]
#ifdef TRACE_CONTEXT
    cmp     r3, #0
    bne     .Lstall
    cbz     r1, .Lread
    movw    r3, #16384
    cmp     r1, r3
    bhi     .Lstall
    ldr     r3, [r2, #4]
    ldr     r0, [r2, #8]
    cmp     r3, r0
    it      eq
    strheq  r1, [r2, #16]
.Lread:
#else
    orrs    r1, r3
    bne     .Lstall
#endif
    ldr     r3, [r2, #4]
    dmb
    ldr     r0, =TRACE_SCRATCH
    str     r3, [r0]
    ldr     r1, [r2, #8]
    cmp     r3, r1
    beq     .Lempty
    ldr     r1, [r2, #12]
    cmp     r1, #25
    blo     .Lstall
    cmp     r1, #39
    bhi     .Lstall
    str     r1, [r0, #4]
    adds    r2, #36
    adds    r3, r0, #8
    add     r12, r3, r1
.Lcopy:
    ldrb    r1, [r2], #1
    strb    r1, [r3], #1
    cmp     r3, r12
    bne     .Lcopy
    subs    r2, r3, r0
    b       .Lreply
.Lempty:
    movs    r1, #0
    str     r1, [r0, #4]
    movs    r2, #8
    b       .Lreply
.Lack:
    cmp     r3, #4
    bne     .Lstall
    ldrh    r1, [r0, #2]
    ldrh    r3, [r0, #4]
    orr     r1, r1, r3, lsl #16
    ldr     r3, [r2, #4]
    cmp     r3, r1
    bne     .Lstall
    dmb
    str     r1, [r2, #8]
    ldr     r0, =TRACE_SCRATCH
    str     r1, [r0]
    movs    r2, #4
.Lreply:
    mov     r1, r0
    ldr     r3, =0x20002620
    str     r1, [r3, #0x4c]
    str     r2, [r3, #0x50]
    movs    r0, #0
    ldr     pc, =0x8a39
.Lnext:
    ldr     pc, =TRACE_NEXT
.Lstall:
    ldr     pc, =0x8bd7
.ltorg
