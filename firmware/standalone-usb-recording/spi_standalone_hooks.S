/* Standalone A+B at power-on selects the opt-in SPI diagnostic. */
.syntax unified
.cpu cortex-m4
.thumb
.text

.equ BOOT_PINS,        0x20002b28
.equ SERVICE_FLAG,     0x20002400
.equ BOOT_USB_RETURN,  0xca09
.equ STOCK_KEYS,       0x9f51
.equ CONFIG_RESUME,    0xabd9

.thumb_func
select_startup:
#ifdef EARLY_SPI_KEYS
    /* 0x943e: the stock decoder has already branched for IPL, service 2
       and service 0x7f. r4 holds the masked key scan from stock 0x9f50. */
    ldr     r1, =STANDALONE_SPI_CHORD
    cmp     r4, r1
    bne     .Lresume_keys
    ldr     r1, =BOOT_PINS
    ldr     r1, [r1]
    tst     r1, #8
    bne     .Lresume_keys
    ldr     r1, =SERVICE_FLAG
    movs    r0, #0x53
    strb    r0, [r1]
    pop.w   {r4, r5, r6, r7, r8, lr}    /* Frame pushed by 0x93e8. */
    ldr     pc, =STANDALONE_SPI_BOOT
.Lresume_keys:
    orr.w   r1, r8, r5                  /* Displaced stock instruction. */
    ldr     pc, =0x9443
#else
    ldr     r0, =BOOT_PINS
    ldr     r0, [r0]
    ubfx    r0, r0, #3, #1
    cbnz    r0, .Lmode_return
    movw    r12, #BOOT_USB_RETURN
    cmp     lr, r12
    bne     .Lmode_return
    push    {r1, lr}
    ldr     r0, =STOCK_KEYS
    blx     r0
    ldr     r1, =STANDALONE_SPI_CHORD
    cmp     r0, r1
    bne     .Lno_service
    ldr     r0, =SERVICE_FLAG
    movs    r1, #0x53
    strb    r1, [r0]
    pop.w   {r1, lr}
    ldr     pc, =STANDALONE_SPI_BOOT
.Lno_service:
    movs    r0, #0
    pop     {r1, pc}
.Lmode_return:
    bx      lr
#endif
.ltorg

#ifndef STANDALONE_CONFIG_OFFSET
#define STANDALONE_CONFIG_OFFSET 0x4c
#endif
.org STANDALONE_CONFIG_OFFSET
.thumb_func
select_usb_config:
    ldr     r2, =SERVICE_FLAG
    ldrb    r2, [r2]
    cmp     r2, #0x53
#ifdef RECORD_CONFIGURATION
    beq     .Lstorage_config
    ldr     pc, =RECORD_CONFIGURATION
.Lstorage_config:
    ldr     r1, =STANDALONE_SPI_PROFILE
#else
    ite     eq
    ldreq   r1, =STANDALONE_SPI_PROFILE
    ldrne   r1, [r3, r1]
#endif
    ldrh    r2, [r1, #2]
    ldr     pc, =CONFIG_RESUME
.ltorg
