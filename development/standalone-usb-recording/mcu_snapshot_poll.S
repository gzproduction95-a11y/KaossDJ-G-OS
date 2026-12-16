/* Runs before the original foreground UART poller. The shared state is
   0 ready, 1 sampling, 2 waiting to send, or 3 sending. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
snapshot_poll:
#ifdef TRACE_MAILBOX
    push    {r4-r6, lr}
#else
    push    {r4, lr}
#endif
    ldr     r4, =SNAPSHOT_CONTEXT+220
    mrs     r2, primask
    cpsid   i
    ldr     r0, [r4]
#ifdef TRACE_MAILBOX
    movs    r5, #0
    cmp     r0, #2
    beq     .Lgates
    cbnz    r0, .Lrestore
    ldr     r6, =TRACE_MAILBOX
    ldrh    r5, [r6, #16]
    cbz     r5, .Lrestore
.Lgates:
#else
    cmp     r0, #2
    bne     .Lrestore
#endif
    ldr     r0, =0x20001c24
    ldr     r1, [r0]
    ldr     r0, =SNAPSHOT_ENTRY+1
    cmp     r1, r0
    bne     .Lrestore
    ldr     r0, =0x20004338
    ldrb    r0, [r0]
    cmp     r0, #1
    bne     .Lrestore
    ldr     r0, =0x20000400
    /* EP0 already checks the latched boot switch. Recheck the current
       runtime mode and live callback owner immediately before sending. */
    ldrb.w  r1, [r0, #0xa70]
    cbnz    r1, .Lrestore
    ldrb    r0, [r0]
    cbz     r0, .Lrestore
#ifdef TRACE_MAILBOX
    cbz     r5, .Lmark
    strh    r1, [r6, #16]     /* r1 is the checked zero mode */
.Lmark:
#endif
    movs    r0, #3
    str     r0, [r4]
    msr     primask, r2
#ifdef TRACE_MAILBOX
    ldr     r6, =0x5d67
    cbnz    r5, .Lpiece
#endif
    movs    r0, #0x70
    movs    r1, #0x7e
#ifdef TRACE_MAILBOX
    blx     r6
#else
    ldr     r3, =0x5d67
    blx     r3
#endif
.Lsent:
    movs    r0, #0
    dmb
    str     r0, [r4]
    b       .Ltail
.Lrestore:
    msr     primask, r2
.Ltail:
#ifdef TRACE_MAILBOX
    pop.w   {r4-r6, lr}
#else
    pop.w   {r4, lr}
#endif
    ldr     pc, =0xb97f
#ifdef TRACE_MAILBOX
.Lpiece:
    subs    r5, #1
    and     r1, r5, #127
    movs    r0, #0x72
    blx     r6
    lsrs    r1, r5, #7
    movs    r0, #0x73
    blx     r6
    b       .Lsent
#endif
.ltorg
