/* Standalone local PCM callback tail. r4 is the stock audio-state pointer.
   Only the acknowledged callback replaces A input with a Q13 unity probe.
   The normal 0x8100 gain routine still produces all local transmit data. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
master_gain_local:
    ldr     r1, [r4, #0x24]
    movw    r0, #(CALLBACK_ADDRESS + 3)
    cmp     r0, r1
    bne     .Llocal
    addw    r0, r4, #0x14c    /* The A input pair in each four-slot frame. */
    mov.w   r1, #0x200000
    movs    r2, #4
.Lframe:
    strd    r1, r1, [r0], #16
    subs    r2, #1
    bne     .Lframe
.Llocal:
    b.w     master_gain_local + (0x8100 - MASTER_GAIN_GATE)
