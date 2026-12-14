/* Offline, maintenance-only MCU profile. Early KDJ3 already intercepted
   exact Standalone A+B. All remaining factory key paths meet at 0x944c.
   Return only for the original three-key IPL handoff. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
recovery_key_result:
    cmp     r0, #1
    bne     .Lpark
    ldr     r1, =0x20002400
    strb    r0, [r1]             /* Replaced factory store. */
    ldr     pc, =0x9451          /* Factory stack restore and return. */
.Lpark:
    cpsid   i
    ldr     r1, =0x20002400
    movs    r0, #0x54
    strb    r0, [r1]
    pop.w   {r4, r5, r6, r7, r8, lr}
.org 0x18
.Lidle:
    wfi
    b       .Lidle
.ltorg
