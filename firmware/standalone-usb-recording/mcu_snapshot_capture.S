/* Only this callback may write capture records. Protect the entry/close
   handoff, never wait for USB and never keep IRQs masked across stock audio. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
snapshot_wrapper:
    push    {r4, lr}
    ldr     r4, =SNAPSHOT_CONTEXT
    mrs     r2, primask
    cpsid   i
    ldr     r0, =0x20001c24
    ldr     r0, [r0]
    ldr     r1, =SNAPSHOT_ENTRY+1
    cmp     r0, r1
    bne     .Ldetached
#ifdef SNAPSHOT_DEFERRED
    ldr     r0, [r4, #220]
    cbnz    r0, .Ldetached
#endif
    movs    r0, #1
    str     r0, [r4, #220]
    msr     primask, r2
    bl      stock_audio_snapshot
    movs    r0, #0
    dmb
    str     r0, [r4, #220]
    pop     {r4, pc}
.Ldetached:
    msr     primask, r2
    pop.w   {r4, lr}
    ldr     pc, =SNAPSHOT_ORIGINAL
.ltorg
#include "stock_audio_snapshot.S"
