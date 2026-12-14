/* Dedicated service thread. Enter instead of the early KDJ3 USB init/WFI.
 * An explicit vendor OUT request from the USB IRQ is the only way to start.
 * Ordinary visits through this loop issue no SPI command before that request. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
recovery_run:
    ldr     r0, =RECOVERY_STATE
    movs    r1, #0
#ifdef RESIDENT_INSTALL
    movs    r2, #9
#elif defined(RECOVERY_THREE)
    movs    r2, #7
#else
    movs    r2, #6
#endif
.Lclear:
    str     r1, [r0], #4
    subs    r2, #1
    bne     .Lclear
    dmb
    ldr     r3, =0x9319              /* Original USB init, including IRQ enable. */
    blx     r3
    movs    r4, #0
    ldr     r5, =(RECOVERY_WORKER + 1)
    ldr     r6, =0xd29d              /* Stock microsecond delay using the system clock. */
.Lpoll:
    mov     r0, r4
    blx     r5
    movw    r0, #1000
    blx     r6
    adds    r4, #1
    b       .Lpoll
.ltorg
