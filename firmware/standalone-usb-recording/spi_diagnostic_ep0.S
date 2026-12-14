/* Read-only access to the factory SSI3 diagnostic range over USB EP0. */
.syntax unified
.cpu cortex-m4
.thumb
.text

.equ SETUP,         0x20002698
.equ USB_STATE,     0x20002620
.equ CONFIGURED,    0x20004338
.equ BOOT_PINS,     0x20002b28
.equ SPI_BUFFER,    0x20002420    /* First 64 bytes of the factory SPI diagnostic buffer. */
.equ STOCK_SETUP,   0xae41
.equ STALL_EP0,     0x8bd7
.equ STOCK_READ_ID, 0xd7d1
.equ STOCK_READ,    0xd7f5
.equ STOCK_EP0_IN,  0x8a39

.thumb_func
diagnostic_setup:
#ifdef STANDALONE_SPI_DIAGNOSTIC
    ldr     r0, =0x20002400
    ldrb    r0, [r0]
    cmp     r0, #0x53
    bne     .Lstock
#endif
    ldr     r0, =SETUP
    ldrb    r1, [r0]
    and     r2, r1, #0x60
    cmp     r2, #0x20       /* The vendor-only profile has no class controls. */
    beq     .Lstall
    cmp     r1, #0x01
    bne     .Lvendor
    ldrb    r2, [r0, #1]
    cmp     r2, #11         /* Only interface 0 and alternate 0 exist. */
    bne     .Lstock
    ldrh    r2, [r0, #2]
    ldr     r3, [r0, #4]
    orrs    r2, r3
    bne     .Lstall
    b       .Lstock
.Lvendor:
    cmp     r1, #0xc0       /* Vendor, device recipient, IN only. */
    bne     .Lstock
    ldrb    r1, [r0, #1]
    subs    r1, #0xa0
    cmp     r1, #1
    bhi     .Lstock
#ifndef STANDALONE_SPI_DIAGNOSTIC
    ldr     r2, =BOOT_PINS
    ldrb    r2, [r2]
    tst     r2, #8
    beq     .Lstall
#endif
    ldr     r2, =CONFIGURED
    ldrb    r2, [r2]
    cmp     r2, #1
    bne     .Lstall
    ldrh    r2, [r0, #6]    /* Requested byte count. */
    ldrh    r3, [r0, #2]    /* Little-endian wValue and wIndex form the offset. */
    ldrh    r0, [r0, #4]
    orr     r3, r3, r0, lsl #16
    cbz     r1, .Lget_id
#ifdef SPI_REGISTER_SNAPSHOT
    cmp     r2, #0
    beq     .Lstall
#else
    cbz     r2, .Lstall
#endif
    cmp     r2, #60         /* A short packet completes the stock EP0 IN path. */
    bhi     .Lstall
    ldr     r0, =0xf0000
    cmp     r3, r0
    bhs     .Lstall
    adds    r1, r2, r3
    cmp     r1, r0
    bhi     .Lstall
    push    {r4, r5, r6, lr}
    mov     r4, r2
    mov     r6, r3
    ldr     r5, =SPI_BUFFER
    mov     r0, r6
    mov     r1, r4
    mov     r2, r5
    ldr     r3, =STOCK_READ
    blx     r3
    b       .Lreply
.Lget_id:
    cmp     r2, #8
#ifdef SPI_REGISTER_SNAPSHOT
    beq     .Lvalid_id_length
    cmp     r2, #40
#endif
    bne     .Lstall
.Lvalid_id_length:
    cbnz    r3, .Lstall
    push    {r4, r5, r6, lr}
#ifdef SPI_REGISTER_SNAPSHOT
    mov     r4, r2
#else
    movs    r4, #8
#endif
    ldr     r5, =SPI_BUFFER
#ifdef SPI_REGISTER_SNAPSHOT
    ldr     r0, =0x334a444b /* KDJ3. */
#elif defined(STANDALONE_SPI_DIAGNOSTIC)
    ldr     r0, =0x324a444b /* KDJ2. */
#else
    ldr     r0, =0x314a444b /* KDJ1. */
#endif
    str     r0, [r5]
    movs    r0, #0
    str     r0, [r5, #4]
    adds    r0, r5, #4
    ldr     r3, =STOCK_READ_ID
    blx     r3
#ifdef SPI_REGISTER_SNAPSHOT
    cmp     r4, #8
    beq     .Lreply
    ldr     r0, =0x4000b000     /* SSI3 CR0, CR1 and CPSR. Skip the data FIFO. */
    ldmia   r0!, {r1, r2}
    adds    r3, r5, #8
    stmia   r3!, {r1, r2}
    ldr     r1, [r0, #8]
    ldr     r0, =0x40007400     /* GPIO D DIR, AFSEL, DEN, PCTL and pin levels. */
    ldr     r2, [r0]
    stmia   r3!, {r1, r2}
    ldr     r1, [r0, #0x20]
    ldr.w   r2, [r0, #0x11c]
    stmia   r3!, {r1, r2}
    ldr.w   r1, [r0, #0x12c]
    ldr     r2, [r0, #-4]
    stmia   r3!, {r1, r2}
#endif
.Lreply:
    ldr     r3, =USB_STATE
    str     r5, [r3, #0x4c]
    str     r4, [r3, #0x50]
    movs    r0, #0
    mov     r1, r5
    mov     r2, r4
    ldr     r3, =STOCK_EP0_IN
    blx     r3
    pop     {r4, r5, r6, pc}
.Lstock:
    ldr     pc, =STOCK_SETUP
.Lstall:
    ldr     pc, =STALL_EP0
.ltorg
