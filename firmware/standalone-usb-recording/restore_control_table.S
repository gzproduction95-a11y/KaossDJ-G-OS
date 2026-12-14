/* Rebuild original table 0xe944 at the original caller's destination. */
.syntax unified
.cpu cortex-m4
.thumb
.text

.equ FIRST_TABLE, 0xe730
#if defined(COMPACT_XOR_LAYOUT)
.equ DELTA,       COMPACT_DELTA_ADDRESS
#elif defined(MASTER_RETURN_LAYOUT)
.equ DELTA,       0xe986
#else
.equ DELTA,       0xe984
#endif
.equ ENTRY_COUNT, 133

.thumb_func
restore_control_table:
    push    {r4-r7, lr}
    ldr     r1, =FIRST_TABLE
    ldr     r2, =DELTA
    adds    r3, r2, #18       /* 17 mask bytes plus alignment byte. */
    movs    r4, #ENTRY_COUNT
.Lmask:
    ldrb    r6, [r2], #1
    movs    r5, #8
.Lword:
#if defined(MASTER_RETURN_LAYOUT) || defined(COMPACT_XOR_LAYOUT)
    ldmia   r1!, {r7}
#else
    ldr     r7, [r1], #4
#endif
    lsrs    r6, r6, #1
    bcc     .Lstore
#ifdef COMPACT_XOR_LAYOUT
    /* Values below 0x80 occupy one byte. The rest start with a high byte >= 0x80. */
    ldrb    r12, [r3], #1
    lsls    lr, r12, #25
    bcc     .Lxor
    ldrb    lr, [r3], #1
    orr     r12, lr, r12, lsl #8
.Lxor:
    eor     r7, r7, r12, lsl #16
#else
    ldrh    r12, [r3], #2
    uxth    r7, r7
    orr     r7, r7, r12, lsl #16
#endif
.Lstore:
#if defined(MASTER_RETURN_LAYOUT) || defined(COMPACT_XOR_LAYOUT)
    stmia   r0!, {r7}
#else
    str     r7, [r0], #4
#endif
    subs    r4, r4, #1
    beq     .Ldone
    subs    r5, r5, #1
    bne     .Lword
    b       .Lmask
.Ldone:
    pop     {r4-r7, pc}
.ltorg
