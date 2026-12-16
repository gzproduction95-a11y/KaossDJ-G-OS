/* Laboratory standalone callback. Copy three blocks of SSI2 before/after
   factory gain, or both SSI input pairs before factory gain. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
stock_audio_snapshot:
    push    {r4-r6, lr}
    ldr     r4, =SNAPSHOT_CONTEXT
    ldr     r1, [r4]                 /* bit 0 of a full word is not sufficient */
    cmp     r1, #1
    bne     .Loriginal
    ldr     r6, [r4, #4]             /* number of committed records */
    cmp     r6, #3
    bhs     .Loriginal
    ldr     r2, [r4, #8]             /* first input frame of this callback */
    adds    r1, r2, #4
    str     r1, [r4, #8]
    and     r1, r2, #63
    cmp     r1, #60                  /* one four-frame block in every 64 frames */
    bne     .Loriginal
    add     r5, r6, r6, lsl #4      /* 68 bytes per record */
    add     r5, r4, r5, lsl #2
    adds    r5, #12
    str     r2, [r5], #4
    ldr     r0, =0x20001d4c         /* decoded input before 0x8100 modifies it */
    bl      .Lcopy
#ifdef SNAPSHOT_DUAL_RX
    ldr     r0, =0x20001d54         /* the other decoded SSI input pair */
    bl      .Lcopy
#endif
    ldr     r3, =SNAPSHOT_ORIGINAL
    blx     r3
#ifndef SNAPSHOT_DUAL_RX
    ldr     r0, =0x20001d8c         /* original output read by the next TX packer */
    bl      .Lcopy
#endif
    dmb
    adds    r6, #1
    str     r6, [r4, #4]             /* publish both halves together */
    pop     {r4-r6, pc}
.Loriginal:
    pop     {r4-r6, lr}
    ldr     r3, =SNAPSHOT_ORIGINAL
    bx      r3
.Lcopy:
    movs    r3, #4
.Lframe:
    ldmia   r0!, {r1,r2}
    stmia   r5!, {r1,r2}
    adds    r0, #8                   /* skip the other pair without changing it */
    subs    r3, #1
    bne     .Lframe
    bx      lr
