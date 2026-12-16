/* Replace the application mode getter used by the 48 kHz profile. Only its
   cold-start call at CA04 loads the stage. PJ2 has not yet been released;
   PB3 is restored before returning to the original USB decision. */
.syntax unified
.cpu cortex-m4
.thumb
.text
#include "master_session_state.inc"
.thumb_func
master_pre_dsp:
    movw    r0, #0xca09
    cmp     lr, r0
    bne     .Lread_switch
    push    {r4, lr}
    ldr     r0, =MASTER_STAGE_READY
    movs    r1, #0
    str     r1, [r0]
    ldr     r0, =0x20002b28
    ldrb    r0, [r0]
    lsls    r0, #28
    bmi     .Lresume
    ldr     r0, =SESSION_CONTEXT  /* r1 still holds zero. */
#ifdef MASTER_STAGE_POLL
    movs    r2, #(SESSION_SUPERVISED_BYTES / 4)
#else
    movs    r2, #(SESSION_CONTEXT_BYTES / 4)
#endif
.Lclear:
    stmia   r0!, {r1}
    subs    r2, #1
    bne     .Lclear
    bl      .Lroute_spi          /* Loop ended with r2 == 0. */
    ldr     r3, =0xd2c5
    blx     r3
    ldr     r3, =MASTER_LOADER
    blx     r3
    movs    r2, #8
    bl      .Lroute_spi
.Lresume:
    movs    r0, #1
    pop     {r4, pc}
.Lread_switch:
    /* Only the CA04 caller wants USB enabled for both positions. Replay
       the two displaced loads, then execute the stock UBFX and return. */
    ldr     r0, =0x20002b28
    ldr     r0, [r0]
    b.w     master_pre_dsp + (0xd77c - 0xff88)
.Lroute_spi:
    ldr     r3, =0x01000020
    ldr     r3, [r3]
    ldr     r3, [r3]
    ldr     r0, =0x40005000
    movs    r1, #8
    bx      r3
.ltorg

#ifdef MASTER_STAGE_POLL
.org 0x64
.thumb_func
master_poll_guard:
    ldr.w   r3, [pc, #-24]  /* The ready pointer in the cold loader's pool. */
    ldr     r3, [r3]
    cbz     r3, .Lstock_poll
    ldr     pc, =MASTER_STAGE_POLL
.Lstock_poll:
    /* Patched to the stock UART poller at the final application address. */
    .word   0
.ltorg
#endif
