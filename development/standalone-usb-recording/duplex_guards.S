/* Compact, flash-resident entry points. An absent stage never calls RAM. */
.syntax unified
.cpu cortex-m4
.thumb
.text

#ifdef DUPLEX_RX_GUARD
.thumb_func
receive_guard:
    ldr     r0, =0x20004a40
    ldr     r0, [r0]
    cbz     r0, .Lstock_receive
    /* The Standalone stage owns EP1 OUT. The Controller's audio-rate
       transition flag isn't needed to publish a completed USB packet. */
    ldr     r0, =0x20004347
    ldrb    r0, [r0]
    lsrs    r0, #1
    bx      lr
.Lstock_receive:
    b.w     receive_guard + (0xbddc - RX_GUARD_ADDRESS)
.ltorg

/* Stock 0xc140 counts four-channel OUT bytes / 12, then 0xc1a2
   reuses that estimate for the IN frame count. Standalone has a stereo
   OUT and independent feedback. Leave capture driven by the measured
   SSI frame count through 0xc28a, including while OUT is open. */
.org 0x1c
.thumb_func
out_accounting:
    ldr     r0, =0x20004a40
    ldr     r0, [r0]
    cbz     r0, .Lstock_count
    bx      lr
.Lstock_count:
    b.w     receive_guard + (0xc140 - RX_GUARD_ADDRESS)
.ltorg

/* Keep the mode pointer private to this 24-byte slot. The R8/R9 guard
   used a literal at 0xeaf0 which now belongs to the MIDI veneer. */
.org 0x68
.thumb_func
capture_guard:
    ldr     r0, =0x20002b28
    ldrb    r0, [r0]
    lsls    r0, #28
    bmi     .Lcontroller_capture
    b.w     receive_guard + (0xcf5e - RX_GUARD_ADDRESS)
.Lcontroller_capture:
    b.w     receive_guard + (0xbddc - RX_GUARD_ADDRESS)
.ltorg
#else

.macro guarded offset, entry, stock
.org \offset
.thumb_func
    ldr     r3, .Lready
    ldr     r3, [r3]
    cbz     r3, 1f
    ldr     pc, =\entry
1:  b.w     .Lbase + (\stock - GUARD_BASE)
.endm

.Lbase:
    guarded 0x00, SETUP_ENTRY, 0xae40
    guarded 0x10, MIDI_ENTRY, 0xb6b8
    guarded 0x20, FEEDBACK_ENTRY, 0xc394

.org 0x30
.thumb_func
    ldr     r3, .Lready
    ldr     r3, [r3]
    cbz     r3, .Lanswer
    ldr     pc, =ALT_ENTRY
.Lanswer:
    mov     r3, r2
    str     r1, [r3, #0x4c]
    b.w     .Lbase + (0xaaea - GUARD_BASE)

.org 0x44
.thumb_func
    ldr     r2, .Lready
    ldr     r2, [r2]
    cmp     r2, #1
    ite     eq
    ldreq   r1, =DESCRIPTOR
    ldrne   r1, [r3, r1]
    ldrh    r2, [r1, #2]
    b.w     .Lbase + (0xabd8 - GUARD_BASE)

.balign 4
.Lready:
    .word   0x20004a40
.ltorg
#endif
