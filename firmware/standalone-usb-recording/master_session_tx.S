/* Foreground Standalone request: R0 seed, R1 signed Q13 gain. R2 is the
   measured delay, or 126/127 for stop/verify dry. Publish a local gain hold
   before the first start or stop message reaches the DSP. */
.syntax unified
.cpu cortex-m4
.thumb
.text
#include "master_session_state.inc"
#ifdef MASTER_AUTOCAL
.equ LAST_START_ACTION, 65
#else
.equ LAST_START_ACTION, 64
#endif
.global master_session_tx
.thumb_func
master_session_tx:
    cmp     r0, #0
    beq     .Linvalid
    cmn.w   r0, #1
    beq     .Linvalid
    sxth    r3, r1
    cmp     r3, r1
    bne     .Linvalid
    cmp     r2, #LAST_START_ACTION
    bls     .Lmode
    cmp     r2, #126
    beq     .Lmode
    cmp     r2, #127
    bne     .Linvalid
.Lmode:
    ldr     r3, =0x20000e70
    ldrb    r3, [r3]
    cmp     r3, #0
    bne     .Linvalid
    push.w  {r3-r9,lr}
    mov     r4, r0
    uxth    r5, r1
    mov     r6, r2
    ldr     r3, =SESSION_CONTEXT
    ldr     r0, [r3, #SESSION_SEED]
    cmp     r6, #LAST_START_ACTION
    bhi     .Lrollback
    cmp     r0, #0
#ifdef MASTER_SUPERVISED
    bne     .Lretry_start
#else
    bne     .Ldenied
#endif
    ldr     r1, =0x20002a2e
    ldrh    r0, [r1]
    cmp     r0, r5
    bne     .Ldenied
    str     r5, [r3, #SESSION_PINNED_GAIN]
    adds    r0, r4, #1
    str     r0, [r3, #SESSION_NEXT]
    movs    r0, #MASTER_WIRE_SETTLE_BLOCKS
    str     r0, [r3, #SESSION_CAPTURE_WAIT]
    movs    r0, #0
    str     r0, [r3, #SESSION_FLAGS]
    str     r0, [r3, #SESSION_FILL]
    str     r0, [r3, #SESSION_PREFIX]
    str     r0, [r3, #SESSION_STOPPING]
#ifdef MASTER_SUPERVISED
    movs    r0, #MASTER_INITIAL_RETRIES
    str     r0, [r3, #SESSION_START_RETRIES]
#endif
    dmb
    str     r4, [r3, #SESSION_SEED]
    b       .Lsend
#ifdef MASTER_SUPERVISED
.Lretry_start:
    cmp     r0, r4
    bne     .Ldenied
    ldr     r0, [r3, #SESSION_FLAGS]
    cmp     r0, #0
    bne     .Ldenied
    ldrh    r1, [r3, #SESSION_PINNED_GAIN]
    cmp     r1, r5
    beq     .Lsend
    b       .Ldenied
#endif
.Lrollback:
    cmp     r4, r0
    bne     .Ldenied
    ldr     r0, [r3, #SESSION_STOPPING]
    cmp     r6, #127
    beq     .Lverify_dry
    cmp     r0, #0
    bne     .Lretry_stop
    ldr     r0, [r3, #SESSION_FLAGS]
    cmp     r0, #2
    blo     .Ldenied
    cmp     r0, #7
    bhi     .Ldenied
    ldr     r1, =0x20002a2e
    ldrh    r0, [r1]
    cmp     r0, r5
    bne     .Ldenied
    str     r5, [r3, #SESSION_PINNED_GAIN]
    movs    r0, #MASTER_DRY_SETTLE_BLOCKS
    str     r0, [r3, #SESSION_DRY_WAIT]
    dmb
    movs    r0, #1
    str     r0, [r3, #SESSION_STOPPING]
    b       .Lsend
.Lretry_stop:
    ldrh    r0, [r3, #SESSION_PINNED_GAIN]
    cmp     r0, r5
    beq     .Lsend
    b       .Ldenied
.Lverify_dry:
    cmp     r0, #0
    beq     .Ldenied
    ldrh    r0, [r3, #SESSION_PINNED_GAIN]
    cmp     r0, r5
    bne     .Ldenied
    ldr     r0, [r3, #SESSION_DRY_WAIT]
    cmp     r0, #0
    bne     .Ldenied
    ldr     r0, [r3, #SESSION_FLAGS]
    cmp     r0, #10
    beq     .Lmark_dry
    cmp     r0, #26
    bne     .Ldenied
.Lmark_dry:
    movs    r0, #2
    str     r0, [r3, #SESSION_STOPPING]
.Lsend:
    movw    r7, #0x5d67
    movs    r0, #0x72
    movs    r1, #0x4d
    mov     r8, r1
    blx     r7
    mov.w   r9, #5
.Lseed:
    and     r1, r4, #127
    lsrs    r4, #7
    bl      .Ldigit
    subs.w  r9, r9, #1
    bne     .Lseed
    movs    r4, #3
.Lgain:
    and     r1, r5, #127
    lsrs    r5, #7
    bl      .Ldigit
    subs    r4, #1
    bne     .Lgain
    mov     r1, r6
    bl      .Ldigit
    movs    r0, #0x74
    mov     r1, r8
    blx     r7
    movs    r0, #1
    pop.w   {r3-r9,pc}
.Ldenied:
    movs    r0, #0
    pop.w   {r3-r9,pc}
.Ldigit:
    lsr.w   r2, r8, #6
    lsl.w   r8, #1
    bic     r8, r8, #128
    orr     r8, r8, r2
    eor     r8, r8, r1
    movs    r0, #0x73
    bx      r7
.Linvalid:
    movs    r0, #0
    bx      lr
.ltorg
