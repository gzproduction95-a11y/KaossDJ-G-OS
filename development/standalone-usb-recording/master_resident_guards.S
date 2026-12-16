/* The factory mixer and parser remain callable with absent/invalid staged
   bytes. Only the Standalone callback pointer is redirected. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
master_local_guard:
    ldr     r0, =MASTER_STAGE_READY
    ldr     r0, [r0]
    cbz     r0, .Lnative_mixer
    ldr     r0, =MASTER_STAGE_CALLBACK
    bx      r0
.Lnative_mixer:
    movw    r0, #0x8101
    bx      r0
.ltorg

.org 0x18
.thumb_func
master_uart_guard:
    ldr     r3, =MASTER_STAGE_READY
    ldr     r3, [r3]
    cbz     r3, .Lnative_uart
    ldr     r3, =MASTER_STAGE_UART
    bx      r3
.Lnative_uart:
    movw    r3, #0xb6b9
    bx      r3
.ltorg
