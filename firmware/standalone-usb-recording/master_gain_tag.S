/* Offline Cortex-M helper for an authorized return block. R0 points to the
   stock PCM output after 0x8100, R1 is this block's session token. Both A
   lanes currently carry the same signed 16-bit Q13 gain. Keep the left lane.
   The right lane carries a token byte and the gain XOR the byte and its
   complement. Both fields still fit ordinary 24-bit PCM and B is untouched. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.global tag_master_return_block
.thumb_func
tag_master_return_block:
.Ltag_master_return_block:
    cbz     r1, .Lreturn
    push    {r4}
    movs    r2, #4
.Lframe:
    ldr     r3, [r0, #4]
    lsr.w   r12, r1, #24
    orr     r4, r12, r12, lsl #8
    eor     r4, r4, #255
    eor     r3, r3, r4, lsl #8
    bfi     r3, r12, #24, #8
    str     r3, [r0, #4]
    adds    r0, #16
    lsls    r1, #8
    subs    r2, #1
    bne     .Lframe
    pop     {r4}
.Lreturn:
    bx      lr
