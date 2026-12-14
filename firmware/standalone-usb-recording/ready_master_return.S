/* Recheck the factory readiness conditions after each bridge scheduler step. */
.syntax unified
.cpu cortex-m4
.thumb
.text

.thumb_func
ready_master_return:
    push    {r4, lr}
    ldr     r4, =0x20002acc
    ldrb    r0, [r4]             /* Factory 4500-tick boot-ready flag. */
    cbz     r0, .Lstock
    ldrb    r0, [r4, #9]         /* One-shot flag in the scheduler's padding. */
    cbnz    r0, .Lstock
    ldr     r0, [r4, #16]        /* Active factory bridge transition. */
    cbnz    r0, .Lstock
    .hword  0xf7ff, 0xffff      /* BL factory mode query. */
    cbnz    r0, .Lstock
    .hword  0xf7ff, 0xffff      /* BL factory UART handshake flag reader. */
    cbz     r0, .Lstock
#ifndef OBSERVE_RETURN
    strb    r0, [r4, #9]
#endif
    movs    r0, #0x71
    movs    r1, #0
    .hword  0xf7ff, 0xffff      /* BL factory B6 control sender. */
#ifdef OBSERVE_RETURN
    ldrb    r0, [r4]             /* Record only after the native sender returns. */
    strb    r0, [r4, #9]
#endif
.Lstock:
    .hword  0xf7ff, 0xffff      /* BL original 0x7B20 scheduler call. */
    pop     {r4, pc}
.ltorg
