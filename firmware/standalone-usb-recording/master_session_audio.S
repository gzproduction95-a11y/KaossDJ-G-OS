/* Standalone audio callback helpers for the negotiated Master route. The
   caller's r4 is the factory audio state. The existing Controller callback
   and the factory USB stereo encoder remain in use. */
.syntax unified
.cpu cortex-m4
.thumb
.text
#include "master_session_state.inc"
.equ FACTORY_LOCAL,         0x8101
.equ FACTORY_ENQUEUE,       0x7d4f
.equ FACTORY_ENQUEUE_INPUT, 0x7da1
.global master_session_local
.thumb_func
master_session_local:
    ldr     r0, =SESSION_CONTEXT
    ldr     r1, [r0, #SESSION_SEED]
#ifdef MASTER_SUPERVISED
    cmp     r1, #0
    beq     .Lsession_native
#else
    cbz     r1, .Lsession_native
#endif
    ldr     r2, [r0, #SESSION_FLAGS]
#ifdef MASTER_SUPERVISED
#ifdef MASTER_AUTOCAL
    cmp     r2, #0
    beq.w   .Lsession_pilot
#else
    cbz     r2, .Lsession_native
#endif
#endif
    cmp     r2, #32
    beq     .Lsession_native
    push    {r4-r8,lr}
    mov     r5, r0
    mov     r6, r2
    ldr     r7, =0x20002a2e
    ldr     r0, [r5, #SESSION_STOPPING]
    cbz     r0, .Lsession_select
    /* Until the DSP has stopped the Master copy and two receive banks drain,
       keep the return in gain format. Then send native dry at the held gain. */
    movs    r6, #2
    cmp     r2, #10
    blo     .Lsession_select
    ldr     r0, [r5, #SESSION_DRY_WAIT]
    cmp     r0, #MASTER_WIRE_SETTLE_BLOCKS
    it      ls
    movls   r6, #0
    cbz     r0, .Lsession_select
    subs    r0, #1
    str     r0, [r5, #SESSION_DRY_WAIT]
.Lsession_select:
    cmp     r6, #3
    bhs     .Lsession_probe
    ldrh    r8, [r7]
#if defined(MASTER_SUPERVISED) && !defined(MASTER_ABORT_READY)
    ldr     r0, [r5, #SESSION_STOPPING]
    cbz     r0, .Lsession_probe  /* First marker uses the live gain. */
#endif
    ldrh    r0, [r5, #SESSION_PINNED_GAIN]
    strh    r0, [r7]            /* Pin A only. The live setting is restored below. */
    cbz     r6, .Lsession_gain
.Lsession_probe:
    addw    r0, r4, #0x14c
    mov.w   r1, #0x200000
    movs    r2, #4
.Lsession_frame:
    strd    r1, r1, [r0], #16
    subs    r2, #1
    bne     .Lsession_frame
.Lsession_gain:
    ldr     r0, =FACTORY_LOCAL
    blx     r0
    cmp     r6, #3
    bhs     .Lsession_follow
    strh    r8, [r7]
    cbz     r6, .Lsession_return
    ldr     r1, [r5, #SESSION_SEED]
    b       .Lsession_tag
.Lsession_follow:
    ldr     r1, [r5, #SESSION_NEXT]
    cmn.w   r1, #1
    beq     .Lsession_last_token
    adds    r2, r1, #1
    cmn.w   r2, #1
    it      ne
    strne   r2, [r5, #SESSION_NEXT]
    b       .Lsession_tag
.Lsession_last_token:
    subs    r1, #1              /* Keep tagged gain on the wire until a coordinated stop. */
.Lsession_tag:
    addw    r0, r4, #0x18c
    bl      .Ltag_master_return_block
.Lsession_return:
    pop     {r4-r8,pc}
.Lsession_native:
    ldr     pc, =FACTORY_LOCAL
.ltorg

#ifdef MASTER_AUTOCAL
.org 0xa0
#else
.org 0xe0
#endif
.global master_session_enqueue
.thumb_func
master_session_enqueue:
    ldr     r3, =SESSION_CONTEXT
    ldr     r0, [r3, #SESSION_SEED]
    cbz     r0, .Lsession_silence
    ldr     r0, [r3, #SESSION_STOPPING]
    cbnz    r0, .Lsession_silence
    ldr     r0, [r3, #SESSION_FLAGS]
    cmp     r0, #3
    blo     .Lsession_silence
    ldr     r0, [r3, #SESSION_CAPTURE_WAIT]
    cbz     r0, .Lsession_master
    subs    r0, #1
    str     r0, [r3, #SESSION_CAPTURE_WAIT]
.Lsession_silence:
    addw    r0, r4, #0x30
#ifdef MASTER_AUTOCAL
    movw    r1, #0x4c48     /* 64 checked zero bytes in the immutable IPL. */
#else
    adr     r1, .Lsilence_pcm
#endif
    movs    r2, #4
    ldr     pc, =FACTORY_ENQUEUE
.Lsession_master:
    ldr     pc, =FACTORY_ENQUEUE_INPUT
.ltorg
.balign 4
#ifndef MASTER_AUTOCAL
.Lsilence_pcm:
    .space 64, 0
#endif

#include "master_gain_tag.S"

#ifdef MASTER_AUTOCAL
/* Training tags occupy the last three bits of positive PCM24 A samples.
   The DSP removes them from the mixer before computing Master. Only echo
   complete, complementary blocks and leave the factory B return intact. */
.thumb_func
.Lsession_pilot:
    push    {r4-r8,lr}
    addw    r5, r4, #0x14c
    ldr     r0, =0x20002a2e
    ldrh    r8, [r0]
    mov     r6, r5
    movs    r7, #4
    movs    r5, #0
.Lpilot_check:
    ldrd    r0, r1, [r6], #16
    cmp     r8, #0
    beq     .Lpilot_pair
    orrs    r2, r0, r1
    lsrs    r2, #11
    bne     .Lpilot_native
.Lpilot_pair:
    tst.w   r0, #0x100
    beq     .Lpilot_native
    eors    r2, r0, r1
    and     r2, r2, #0x700
    cmp     r2, #0x600
    bne     .Lpilot_native
    /* 0x8100 scales the input in place. Preserve the four original
       left digits in r5, low byte first. The right is the complement. */
    ubfx    r0, r0, #8, #3
    lsrs    r5, #8
    orr     r5, r5, r0, lsl #24
    subs    r7, #1
    bne     .Lpilot_check
    ldr     r0, =FACTORY_LOCAL
    blx     r0
    addw    r6, r4, #0x18c
    movs    r7, #4
.Lpilot_echo:
    uxtb    r0, r5
    lsls    r0, #8
    eor     r1, r0, #0x600
    lsrs    r5, #8
    strd    r0, r1, [r6], #16
    subs    r7, #1
    bne     .Lpilot_echo
    pop     {r4-r8,pc}
.Lpilot_native:
    pop.w   {r4-r8,lr}
    b.w     .Lsession_native
.ltorg
#endif
