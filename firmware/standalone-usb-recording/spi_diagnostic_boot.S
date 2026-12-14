/* Legacy image uses Controller. The opt-in image reaches this code from Standalone. */
.syntax unified
.cpu cortex-m4
.thumb
.text

#ifdef STANDALONE_SPI_DIAGNOSTIC
.equ SERVICE_FLAG, 0x20002400

.thumb_func
diagnostic_boot:
    /* Continue at the stock GPIO, frame-clock checks, delay and SSI init. */
    ldr     r7, =0x01000000
    ldr     r5, =SERVICE_FLAG
    mov.w   r8, #0         /* Factory diagnostic's non-halting branch. */
#ifndef EARLY_SPI_KEYS
    /* The late-entry version has already traversed the normal PB3-high step. */
    ldr     r4, [r7, #0x20]
    ldr     r3, [r4]
    ldr     r0, =0x40005000
    movs    r1, #8
    movs    r2, #0
    blx     r3
#endif
    ldr     pc, =0x957f
.ltorg

.org 0x34
.thumb_func
service_or_stock_flash_test:
    ldr     r0, =SERVICE_FLAG
    ldrb    r0, [r0]
    cmp     r0, #0x53
    bne     .Lstock_flash_test
    /* This branch runs before the factory diagnostic's first SPI transaction. */
#ifdef SPI_REGISTER_SNAPSHOT
    ldr     r4, [r7, #0x20]    /* Factory diagnostic preserved the ROM base. */
#else
    ldr     r4, =0x01000020
    ldr     r4, [r4]
#endif
    ldr     r0, =0x4003d000
    movs    r1, #3
    ldr     r3, [r4, #0x70]
    blx     r3
    ldr     r3, =0x9319
    blx     r3
.Lwait:
    wfi
    b       .Lwait
.Lstock_flash_test:
    add.w   r8, r5, #0x20
    ldr     pc, =0x9677
.ltorg
#else
.thumb_func
diagnostic_boot:
    /* Match the stock flash-test preamble at 0x9648. PJ2 stays low because
       this branch never reaches the normal audio startup at 0xCA84. */
    ldr     r0, =0x01000044
    ldr     r0, [r0]
    ldr     r3, [r0, #0x18]
    ldr     r0, =0xf0000808
    blx     r3
    ldr     r4, =0x01000020
    ldr     r4, [r4]
    ldr     r5, =0x4003d000
    mov     r0, r5
    movs    r1, #4
    ldr     r3, [r4, #0x3c]
    blx     r3
    mov     r0, r5
    movs    r1, #4
    movs    r2, #0
    ldr     r3, [r4]
    blx     r3
    ldr     r0, =100000
    ldr     r3, =0xd29d     /* Stock flash-test delay. */
    blx     r3
    ldr     r3, =0xd2c5     /* Configure SSI3 exactly once. */
    blx     r3
    ldr     r3, =0x9319     /* Original USB init registers and enables its IRQ. */
    blx     r3
.Lwait:
    wfi
    b       .Lwait
.ltorg
#endif
