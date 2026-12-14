/* Cold-start prototype: load fixed bytes through the stock read-only SSI3
   routine. Publish readiness only after checking the exact linked payload.
   Caller must run before either of the affected callbacks can execute. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.global load_master_stage
.thumb_func
load_master_stage:
    push    {r4-r8,lr}
    ldr     r8, =MASTER_STAGE_READY
    movs    r0, #0
    str     r0, [r8]
#ifdef MASTER_STAGE_SINGLE_READ
    ldr     r0, =MASTER_STAGE_SOURCE
    movw    r1, #MASTER_STAGE_LENGTH
    ldr     r2, =MASTER_STAGE_BASE
    ldr     r3, =0xd7f5
    blx     r3
#else
    ldr     r4, =MASTER_STAGE_SOURCE
    ldr     r5, =MASTER_STAGE_BASE
    movw    r6, #MASTER_STAGE_LENGTH
    ldr     r7, =0xd7f5
.Lread:
    mov     r0, r4
    mov.w   r1, #256
    cmp     r6, r1
    it      lo
    movlo   r1, r6
    add     r4, r1
    subs    r6, r1
    mov     r2, r5
    add     r5, r1
    blx     r7
    cmp     r6, #0
    bne     .Lread
#endif

    ldr     r4, =MASTER_STAGE_BASE
    movw    r5, #MASTER_STAGE_LENGTH
    ldr     r7, =0xedb88320
    mov.w   r6, #-1
.Lcrc_byte:
    ldrb    r0, [r4], #1
    eors    r6, r0
    movs    r1, #8
.Lcrc_bit:
    lsrs    r6, #1
    it      cs
    eorcs   r6, r7
    subs    r1, #1
    bne     .Lcrc_bit
    subs    r5, #1
    bne     .Lcrc_byte
    mvns    r6, r6
    ldr     r0, =MASTER_STAGE_CRC
    cmp     r6, r0
    bne     .Lreject
    dsb
    isb
    movs    r0, #1
    str     r0, [r8]
    pop     {r4-r8,pc}
.Lreject:
    ldr     r4, =MASTER_STAGE_BASE
    movw    r5, #MASTER_STAGE_LENGTH
    movs    r0, #0
.Lwipe:
    strb    r0, [r4], #1
    subs    r5, #1
    bne     .Lwipe
    pop     {r4-r8,pc}
.ltorg
