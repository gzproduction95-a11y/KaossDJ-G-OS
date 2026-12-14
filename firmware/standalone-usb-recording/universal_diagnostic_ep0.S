/* Read-only additions to KDJ5. Unlisted requests go to its original setup
   handler. KDJ3 retains its exact buffered SPI and named-register reads. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
universal_setup:
    ldr     r3, =0x20002400
    ldrb    r0, [r3]
    cmp     r0, #0x53
    bne     .Lkdj5
    add.w   r0, r3, #0x298
    ldrb    r1, [r0]
    cmp     r1, #0xc0
    bne     .Lkdj5
    ldrb    r1, [r0, #1]
    cmp     r1, #0xa0
    beq     .Lgate
    cmp     r1, #0xa1
    beq     .Lgate
    cmp     r1, #0xd3
    beq     .Lgate
    cmp     r1, #0xd7
    bne     .Lkdj5
.Lgate:
    ldr     r2, =0x20004338
    ldrb    r2, [r2]
    cmp     r2, #1
    bne     .Lstall
    ldrb.w  r2, [r3, #0x728]
    tst     r2, #8
    bne     .Lstall
    cmp     r1, #0xa1
    bls     .Lkdj3
    ldrh    r2, [r0, #6]
    ldrh    r3, [r0, #2]
    ldrh    r0, [r0, #4]
    cmp     r1, #0xd7
    beq     .Lcapabilities

    /* wValue is a byte offset; wIndex selects one of two bounded spaces. */
    subs    r1, r2, #1
    cmp     r1, #59
    bhi     .Lstall
    adds    r1, r1, r3
    cbz     r0, .Lflash
    cmp     r0, #1
    bne     .Lstall
    cmp.w   r1, #0x6000
    bhs     .Lstall
    add.w   r1, r3, #0x20000000
    b       .Lreply
.Lflash:
    cmp.w   r1, #0x10000
    bhs     .Lstall
    /* FMPRE0 has one read permission bit per 2 KiB flash block. A short
       reply can cross at most one boundary; validate both endpoints. */
    ldr     r0, =0x400fe200
    ldr     r0, [r0]
    lsrs    r1, #11
    lsr.w   r1, r0, r1
    lsls    r1, #31
    bpl     .Lstall
    lsr.w   r1, r3, #11
    lsr.w   r1, r0, r1
    lsls    r1, #31
    bpl     .Lstall
    mov     r1, r3
    b       .Lreply
.Lcapabilities:
    orrs    r0, r3
    bne     .Lstall
    cmp     r2, #16
    bne     .Lstall
    adr     r1, .Lcapability_data
.Lreply:
    ldr     r3, =0x20002620
    str     r1, [r3, #0x4c]
    str     r2, [r3, #0x50]
    movs    r0, #0
    ldr     pc, =0x8a39
.Lkdj3:
    ldr     pc, =KDJ3_HANDLER
.Lkdj5:
    ldr     pc, =KDJ5_HANDLER
.Lstall:
    ldr     pc, =0x8bd7
.balign 4
.Lcapability_data:
    .ascii "KDJ6"
    .word 1, 0x0f, 60
.ltorg
