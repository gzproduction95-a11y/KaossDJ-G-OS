/* Fixed read-only D6 response after the common service/configuration guards.
 * R0 is the setup buffer, R2 the request type. No flash data address or
 * payload comes from USB. Both profile fragments repeat the KDP1 header. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
recovery_probe:
    cmp     r2, #0xc0
    bne     .Lstall
    ldrh    r2, [r0, #4]
    cmp     r2, #0
    bne     .Lstall
    ldrh    r1, [r0, #2]
    cmp     r1, #1
    bhi     .Lstall
    ldrh    r2, [r0, #6]
    ite     eq
    moveq   r3, #44
    movne   r3, #56
    cmp     r2, r3
    bne     .Lstall
    ldr     r0, =RECOVERY_STATE
    ldr     r2, [r0]
    cmp     r2, #0
    bne     .Lstall
    ldr     r2, [r0, #4]
    cbz     r2, .Lprobe
    cmp     r2, #10
    bne     .Lstall
.Lprobe:
    push    {r4-r8, lr}
    ldr     r4, =RECOVERY_SCRATCH
    subs    r5, r3, #8                   /* SFDP count: 48 or 36 */
    cmp     r1, #0
    ite     eq
    moveq   r6, #0
    movne   r6, #48                      /* Only fixed second fragment offset */
    ldr     r3, =0xd88d                  /* Factory Read Status Register 05h */
    blx     r3
    tst     r0, #1
    bne     .Lbusy
    strb    r0, [r4, #7]
    ldr     r0, =0x3150444b              /* "KDP1" */
    str     r0, [r4]
    adds    r0, r4, #4
    ldr     r3, =0xd7d1                  /* Factory JEDEC ID 9Fh, exactly 3 bytes */
    blx     r3
    ldr     r3, =0xd34d                  /* CS asserted */
    blx     r3
    ldr     r7, =0xd35f                  /* Factory byte exchange */
    movs    r0, #0x5a
    blx     r7
    movs    r0, #0                       /* 24-bit address, MSB first */
    blx     r7
    movs    r0, #0
    blx     r7
    mov     r0, r6
    blx     r7
    movs    r0, #0                       /* One dummy byte */
    blx     r7
    adds    r6, r4, #8
    mov     r8, r5
.Lread:
    movs    r0, #0
    blx     r7
    strb    r0, [r6], #1
    subs.w  r8, r8, #1
    bne     .Lread
    ldr     r3, =0xd38d                  /* CS released */
    blx     r3
    mov     r1, r4
    adds    r2, r5, #8
    pop.w   {r4-r8, lr}
    ldr     r3, =0x20002620              /* Native EP0 IN, short packet */
    str     r1, [r3, #0x4c]
    str     r2, [r3, #0x50]
    movs    r0, #0
    ldr     pc, =0x8a39
.Lbusy:
    pop.w   {r4-r8, lr}
.Lstall:
    ldr     pc, =0x8bd7
.ltorg
