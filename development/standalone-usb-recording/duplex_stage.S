/* Entry veneers for native contexts. The C code obeys the Thumb ABI. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
    push    {r3, lr}
    ldr     r3, =DO_SETUP
    blx     r3
    cmp     r0, #0
    pop.w   {r3, lr}
    bne     .Lstall
    ldr     pc, =0xae41
.Lstall:
    ldr     pc, =0x8bd7
.ltorg

.org 0x24
.thumb_func
    mov     r0, r1
    ldr     pc, =DO_MIDI
.ltorg

.org 0x30
.thumb_func
    push    {r1-r3, lr}
    mov     r0, r1
    ldr     r3, =DO_ALT
    blx     r3
    pop.w   {r1-r3, lr}
    mov     r3, r2
    str     r1, [r3, #0x4c]
    movs    r0, #0
    ldr     pc, =0xaaeb
.ltorg

.org 0x54
.thumb_func
    push    {r3, lr}
    ldr     r3, =DO_LOCAL
    blx     r3
    cmp     r0, #0
    pop.w   {r3, lr}
    it      eq
    ldreq   pc, =NATIVE_LOCAL
    bx      lr
.ltorg
