/* KDJ4 reads SPI identity, flash and SFDP. KDJ5 uses the same SFDP
   requests and a read-only index into the on-chip boot area. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
preflight_setup:
    ldr     r3, =0x20002400
    ldrb    r2, [r3]
    cmp     r2, #0x53
    bne     .Lstock
    add.w   r0, r3, #0x298
    ldrb    r1, [r0]
    cmp     r1, #0xc0
    beq     .Lvendor
    tst     r1, #0x60
    bne     .Lstall               /* No class requests or vendor OUT/other recipients. */
    cmp     r1, #1
    bne     .Lstock
    ldrb    r1, [r0, #1]
    cmp     r1, #11
    bne     .Lstock
    ldrh    r1, [r0, #2]
    ldr     r2, [r0, #4]
    orrs    r1, r2
    bne     .Lstall
.Lstock:
    b.w     preflight_setup + (0xae40 - HANDLER_ADDRESS)
.Lvendor:
    ldr     r2, =0x20004338
    ldrb    r2, [r2]
    cmp     r2, #1
    bne     .Lstall
    ldrb.w  r2, [r3, #0x728]     /* boot latch 0x20002B28 */
    lsls    r2, #28
    bmi     .Lstall
    ldrb    r1, [r0, #1]
    ldrh    r2, [r0, #6]
    ldrh    r3, [r0, #2]
    ldrh    r0, [r0, #4]
#ifdef BOOT_PREFLIGHT
    cbnz    r0, .Lstall
    cmp     r1, #0xd2
    beq     .Linternal
#else
    cmp     r1, #0xa1
    beq     .Ldata
    cbnz    r0, .Lstall
    cmp     r1, #0xa0
    bne     .Lparameters
    cbnz    r3, .Lstall
    cmp     r2, #8
    bne     .Lstall
    b       .Lidentity
#endif
.Lparameters:
    cmp     r1, #0xd6
    bne     .Lstall
    cmp     r3, #1
    bhi     .Lstall
    ite     eq
    moveq   r0, #44
    movne   r0, #56
    cmp     r2, r0
    bne     .Lstall
.Lidentity:
    push    {r3-r7, lr}
    mov     r4, r2
    movs    r1, #48
    muls    r3, r1, r3
    mov     r6, r3
    ldr     r5, =0x20002420
    bl      preflight_setup + (0xd88c - HANDLER_ADDRESS)
    lsls    r1, r0, #31
    bmi     .Lbusy
    mov     r7, r0
#ifdef BOOT_PREFLIGHT
    ldr     r0, =0x354a444b      /* KDJ5 */
#else
    ldr     r0, =0x344a444b      /* KDJ4 */
#endif
    str     r0, [r5]
    adds    r0, r5, #4
    bl      preflight_setup + (0xd7d0 - HANDLER_ADDRESS)
#ifndef BOOT_PREFLIGHT
    cmp     r4, #8
    beq     .Lstatus
#endif
    bl      .Lsfdp
.Lstatus:
    strb    r7, [r5, #7]       /* discard the dummy byte by restoring status */
    b       .Lreply
.Lstall:
    b.w     preflight_setup + (0x8bd6 - HANDLER_ADDRESS)
.Lsfdp:
    push    {r3-r7, lr}        /* Same frame as the native array-read routine. */
    mov     r0, r6
    adds    r6, r5, #7
    mov     r5, r0
    subs    r4, #7             /* dummy plus the requested parameter bytes */
    bl      preflight_setup + (0xd34c - HANDLER_ADDRESS)
    movs    r0, #0x5a
    b.w     preflight_setup + (0xd802 - HANDLER_ADDRESS)
#ifdef BOOT_PREFLIGHT
.Linternal:
    ldr     r0, =0x400fe000
    cmp     r2, #12
    beq     .Lregisters
    cmp     r2, #32
    bne     .Lstall
    cmp.w   r3, #640             /* 640 aligned chunks, exactly 0x5000 bytes. */
    bhs     .Lstall
    ldr.w   r1, [r0,#0x200]
    ubfx    r1, r1, #0, #10      /* First ten 2 KiB blocks must allow data reads. */
    movw    r0, #1023
    cmp     r1, r0
    bne     .Lstall
    push    {r3-r7, lr}
    mov     r4, r2
    ldr     r5, =0x20002420
    mov     r0, r5
    lsls    r1, r3, #5
    bl      preflight_setup + (0xd8a8 - HANDLER_ADDRESS)
    b       .Lreply
.Lregisters:
    cmp     r3, #0
    bne     .Lstall
    push    {r3-r7, lr}
    mov     r4, r2
    ldr     r5, =0x20002420
    ldr.w   r1, [r0,#0x1d0]      /* BOOTCFG */
    ldr.w   r2, [r0,#0x200]       /* FMPRE0 */
    ldr.w   r3, [r0,#0x400]       /* FMPPE0 */
    stmia   r5, {r1-r3}
#else
.Ldata:
    subs    r1, r2, #1
    cmp     r1, #59
    bhi     .Lstall
    cmp     r0, #14
    bhi     .Lstall
    orr     r3, r3, r0, lsl #16
    adds    r1, r3, r2
    cmp.w   r1, #0xf0000
    bhi     .Lstall
    push    {r3-r7, lr}
    mov     r4, r2
    ldr     r5, =0x20002420
    mov     r0, r3
    mov     r1, r4
    mov     r2, r5
    bl      preflight_setup + (0xd7f4 - HANDLER_ADDRESS)
#endif
.Lreply:
    add.w   r3, r5, #0x200
    str     r5, [r3, #0x4c]
    str     r4, [r3, #0x50]
    movs    r0, #0
    mov     r1, r5
    mov     r2, r4
    bl      preflight_setup + (0x8a38 - HANDLER_ADDRESS)
    pop     {r3-r7, pc}
.Lbusy:
    pop.w   {r3-r7, lr}
    b       .Lstall
.ltorg
