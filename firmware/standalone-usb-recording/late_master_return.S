/* Replace the stock boot-ready tail. r4 points to 0x20002acc. */
.syntax unified
.cpu cortex-m4
.thumb
.text

.thumb_func
late_master_return:
    movs    r0, #1
    strb    r0, [r4]             /* Preserve the original boot-ready flag. */
    ldr     r0, [r4, #16]        /* 0x20002adc, active bridge sequence. */
    cbnz    r0, .Ldone
    .hword  0xf7ff               /* Patched to BL READ_MODE by firmware_layout.py. */
    .hword  0xffff
    cbnz    r0, .Ldone
    ldr     r0, =0x20000400     /* Peer handshake flag set by stock UART parser. */
    ldrb    r0, [r0]
    cbz     r0, .Ldone
    movs    r0, #0x71
    movs    r1, #0
    .hword  0xf7ff               /* Patched to BL SEND_INTERNAL_CONTROL. */
    .hword  0xffff
.Ldone:
    pop     {r2, r3, r4, pc}
.ltorg
