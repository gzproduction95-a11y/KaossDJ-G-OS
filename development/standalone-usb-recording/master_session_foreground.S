/* Runs in the native foreground UART task. The calibrated delay is fixed
   for this build. Frame progress is sampled from received host SOF packets. */
.syntax unified
.cpu cortex-m4
.thumb
.text
#include "master_session_state.inc"
.equ FRAME_STALE_TICKS, 32 /* Eight milliseconds at the stock 4 kHz display tick. */
.equ UART_RETRY_TICKS, 64
.thumb_func
master_session_service:
    push    {r4-r8,lr}
    ldr     r4, =SESSION_CONTEXT
    ldr     r0, =0x20000e70
    ldrb    r0, [r0]
    cmp     r0, #0
    bne     .Lnative
#ifdef MASTER_DUPLEX
    ldr     r0, =DUPLEX_SERVICE
    blx     r0
#endif
    ldr     r0, =0x20004364
    ldr     r5, [r0]
    ldr     r0, =0x4005000c
    ldrh    r1, [r0]
    ubfx    r1, r1, #0, #11
    ldr     r0, [r4, #SESSION_FRAME_STATE]
    ldr     r2, [r4, #SESSION_USB_FRAME]
    str     r1, [r4, #SESSION_USB_FRAME]
    cbz     r0, .Lfirst_frame
    cmp     r1, r2
    beq     .Lframe_age
    movs    r0, #2
    str     r0, [r4, #SESSION_FRAME_STATE]
    str     r5, [r4, #SESSION_FRAME_TICK]
.Lframe_age:
    cmp     r0, #2
    bne     .Lno_host
    ldr     r0, [r4, #SESSION_FRAME_TICK]
    subs    r0, r5, r0
    cmp     r0, #FRAME_STALE_TICKS
    bhs     .Lno_host
    ldr     r0, =0x20004338
    ldrb    r1, [r0]
    cmp     r1, #1
    bne     .Lno_host
    ldrb    r1, [r0, #0x10]
    cmp     r1, #2
#ifdef MASTER_DUPLEX
    beq     .Lcheck_audio
    ldrb    r1, [r0, #0xf]
    cmp     r1, #2
#endif
    bne     .Lno_host
.Lcheck_audio:
    ldr     r0, =0x20001c00
    ldrb    r1, [r0, #9]
#ifdef MASTER_DUPLEX
    cbnz    r1, .Lcallback_check
    ldrb    r1, [r0, #8]
#endif
    cbz     r1, .Lno_host
.Lcallback_check:
    ldr     r1, [r0, #0x24]
    ldr     r0, =MASTER_LOCAL_GUARD
    cmp     r1, r0
    bne     .Lno_host
    ldr     r0, =0x20000400
    ldrb    r0, [r0]
    cbz     r0, .Lno_host
    movs    r6, #1
    b       .Lstate
.Lfirst_frame:
    movs    r0, #1
    str     r0, [r4, #SESSION_FRAME_STATE]
.Lno_host:
    movs    r6, #0
.Lstate:
    ldr     r7, [r4, #SESSION_FLAGS]
    ldr     r8, [r4, #SESSION_SEED]
    cmp     r7, #32
    bne     .Lnext
    /* Keep the last token until the next session to separate UART replies. */
    movs    r0, #0
    str     r0, [r4, #SESSION_SEED]
    str     r0, [r4, #SESSION_FLAGS]
    str     r0, [r4, #SESSION_STOPPING]
    mov     r8, r0
.Lnext:
    cmp     r8, #0
    bne     .Lactive
#ifdef MASTER_ABORT_READY
    cmp     r6, #0
    beq     .Lnative
#else
    cbz     r6, .Lnative
#endif
    ldr     r7, [r4, #SESSION_USB_OPEN]
    ldr     r0, [r4, #SESSION_CLAIMED_OPEN]
    cmp     r0, r7
    beq     .Lnative
    ldr     r0, [r4, #SESSION_NEXT]
    adds    r0, #1
    cmn.w   r0, #1
    it      eq
    moveq   r0, #1
    movs    r2, #MASTER_DELAY
    bl      .Ltransmit
    cbz     r0, .Lnative
    str     r7, [r4, #SESSION_CLAIMED_OPEN]
    b       .Lpaced
.Lactive:
    ldr     r0, [r4, #SESSION_STOPPING]
    cbnz    r0, .Lpace_check
    cbz     r6, .Lpace_check
    ldr     r0, [r4, #SESSION_USB_OPEN]
    str     r0, [r4, #SESSION_CLAIMED_OPEN]
.Lpace_check:
    ldr     r0, [r4, #SESSION_UART_TICK]
    subs    r0, r5, r0
    cmp     r0, #UART_RETRY_TICKS
    blo     .Lnative
    ldr     r0, [r4, #SESSION_STOPPING]
    cbnz    r0, .Lstopping
    cbnz    r6, .Lpoll
    cmp     r7, #2
    blo     .Lpoll
.Lstart_stop:
    movs    r2, #126
    b       .Lcommand
.Lstopping:
    cmp     r7, #10
    blo     .Lretry_stop
    bne     .Lpoll
    ldr     r0, [r4, #SESSION_DRY_WAIT]
    cbnz    r0, .Lpoll
    movs    r2, #127
    b       .Lcommand
.Lretry_stop:
    movs    r2, #126
.Lcommand:
    mov     r0, r8
    bl      .Ltransmit
#ifdef MASTER_DUPLEX
    b       .Lsend_poll
#else
    b       .Lpaced
#endif
.Lpoll:
#ifdef MASTER_ABORT_READY
    cmp     r7, #2
    bhi     .Lsend_poll
#else
    cbnz    r7, .Lsend_poll
#endif
    cbz     r6, .Lexpire_start
    ldr     r0, [r4, #SESSION_START_RETRIES]
    subs    r0, #1
    bmi     .Lexpire_start
    str     r0, [r4, #SESSION_START_RETRIES]
#ifdef MASTER_ABORT_READY
    cmp     r7, #2
    beq     .Lsend_poll
#endif
    mov     r0, r8
    movs    r2, #MASTER_DELAY
    bl      .Ltransmit
.Lsend_poll:
    movs    r0, #0x75
    movs    r1, #0x4d
    movw    r3, #0x5d67
    blx     r3
.Lpaced:
    str     r5, [r4, #SESSION_UART_TICK]
    b       .Lnative
.Lexpire_start:
#ifdef MASTER_ABORT_READY
    /* The ready phase already uses the wire. Roll it back before disarming. */
    cmp     r7, #2
    beq     .Lstart_stop
#endif
    /* Without a ready reply the audio path has never sent a gain marker. */
    str     r7, [r4, #SESSION_SEED]   /* This path is only reachable in phase 0. */
.Lnative:
    pop.w   {r4-r8,lr}
    movw    r3, #0xb97f
    bx      r3
.Ltransmit:
    ldr     r1, [r4, #SESSION_STOPPING]
    cbnz    r1, .Lpinned_gain
    cmp     r2, #MASTER_DELAY
    bne     .Llive_gain
    cmp     r8, #0
    bne     .Lpinned_gain
.Llive_gain:
    ldr     r1, =0x20002a2e
    ldrsh   r1, [r1]
    ldr     pc, =MASTER_SESSION_TX
.Lpinned_gain:
    ldrsh   r1, [r4, #SESSION_PINNED_GAIN]
    ldr     pc, =MASTER_SESSION_TX
.ltorg
