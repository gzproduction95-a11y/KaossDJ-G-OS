/* R0 points to a complete DSP UART reply, R1 is the byte count, R2 the
   current session seed, and R3 the last accepted flags. Return new flags or
   zero. The caller owns UART framing and leaves the audio callback alone
   on a rejected reply. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.global master_session_ack
.equ SESSION_BEGIN, 0x72
.equ SESSION_DIGIT, 0x73
.equ SESSION_END, 0x74
.equ SESSION_POLL, 0x75
.thumb_func
master_session_ack:
.Lmaster_session_ack:
    cmp     r1, #24
    bne     .Lbad_size
    push    {r4-r6, lr}
    ldrb    r1, [r0], #1
    cmp     r1, #0xb6
    bne     .Lbad
    ldrb    r1, [r0], #1
    cmp     r1, #SESSION_BEGIN
    bne     .Lbad
    ldrb    r1, [r0], #1
    cmp     r1, #0x4d
    bne     .Lbad
    movs    r4, #5
    movs    r5, #0
.Ldigits:
    ldrb    r1, [r0], #1
    cmp     r1, #0xb6
    bne     .Lbad
    ldrb    r1, [r0], #1
    cmp     r1, #SESSION_DIGIT
    bne     .Lbad
    ldrb    r1, [r0], #1
    and     r6, r2, #127
    cmp     r1, r6
    bne     .Lbad
    eors    r5, r1
    lsrs    r2, #7
    subs    r4, #1
    bne     .Ldigits
    ldrb    r1, [r0], #1
    cmp     r1, #0xb6
    bne     .Lbad
    ldrb    r1, [r0], #1
    cmp     r1, #SESSION_END
    bne     .Lbad
    ldrb    r6, [r0], #1
    ldrb    r1, [r0], #1
    cmp     r1, #0xb6
    bne     .Lbad
    ldrb    r1, [r0], #1
    cmp     r1, #SESSION_POLL
    bne     .Lbad
    ldrb    r0, [r0]
    cmp     r0, r3
    blo     .Lbad
    eors    r5, r0
    cmp     r5, r6
    bne     .Lbad
    cmp     r0, #2
    beq     .Ldone
    cmp     r3, #2
    blo     .Lbad
    cmp     r0, #3
    beq     .Ldone
#ifdef MASTER_ABORT_READY
    /* A coordinated stop is also legal before activation. The RX caller
       still requires an outstanding stop and the original seed/checksum. */
    cmp     r0, #10
    beq     .Ldone
#endif
    cmp     r3, #3
    blo     .Lbad
    cmp     r0, #7
    beq     .Ldone
#ifndef MASTER_ABORT_READY
    cmp     r0, #10
    beq     .Ldone
#endif
    cmp     r3, #10
    blo     .Lbad
    cmp     r0, #26
    beq     .Ldone
    cmp     r0, #32
    beq     .Ldone
.Lbad:
    movs    r0, #0
.Ldone:
    pop     {r4-r6, pc}
.Lbad_size:
    movs    r0, #0
    bx      lr
