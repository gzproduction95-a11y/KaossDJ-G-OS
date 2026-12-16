/* Read one stock-format panel report on demand through the factory scheduler.
   Requests use the normal Controller USB setup path, never the IPL path. */
.syntax unified
.cpu cortex-m4
.thumb
.text

.macro tail to
    b.w panel_code + (\to - PANEL_CODE)
.endm

.thumb_func
panel_code:
    ldr r1, =PANEL_RAM
    movs r2, #0
    str r2, [r1]              /* Sequence zero indicates no completed read. */
    str r2, [r1, #24]         /* Pending and active read length. */
    tail 0xc4d0

.org 0x10
.thumb_func
panel_read:
    ldr r0, =PANEL_RAM
    ldrb r2, [r0, #24]
    cbz r2, .Lread_original
    strb r2, [r0, #25]
    movs r3, #0
    strb r3, [r0, #24]
    strb.w r2, [r4, #0x21]
    cmp r2, #14
    bne .Lread_original
    /* Keep the boot/configuration bytes in the stock scheduler's buffer. */
    ldr r2, [r4, #0x28]
    ldrh r3, [r4, #0x2c]
    str r2, [r0, #28]
    strh r3, [r0, #32]
.Lread_original:
    add.w r1, r4, #0x20
    tail 0xa23c

.org 0x44
.thumb_func
panel_publish:
    push {r4, lr}
    ldr r1, =0xc6a3
    blx r1
    ldr r1, =PANEL_RAM
    ldrb r2, [r1, #25]
    cbz r2, .Lpublish_done
    /* USB can interrupt the panel scheduler. Publish an entire record at once. */
    mrs r12, primask
    cpsid i
    str r0, [r1, #4]
    strb r2, [r1, #8]
    movs r3, #0
    strb r3, [r1, #9]
    strb r3, [r1, #25]
    strh r3, [r1, #10]
    str r3, [r1, #12]
    str r3, [r1, #16]
    str r3, [r1, #20]
    cbnz r0, .Lrestore
    add.w r3, r4, #0x20
    add.w r4, r1, #10
.Lcopy:
    ldrb lr, [r3], #1
    strb lr, [r4], #1
    subs r2, #1
    bne .Lcopy
.Lrestore:
    ldrb r2, [r1, #8]
    cmp r2, #14
    bne .Lsequence
    ldr r4, [sp]
    ldr r2, [r1, #28]
    ldrh r3, [r1, #32]
    str r2, [r4, #0x28]
    strh r3, [r4, #0x2c]
.Lsequence:
    ldr r2, [r1]
    adds r2, #1
    it eq
    moveq r2, #1
    str r2, [r1]
    msr primask, r12
.Lpublish_done:
    pop {r4, pc}

.org 0xc8
.thumb_func
panel_setup:
    ldr r3, =0x20002698
    ldrh r0, [r3]
    movw r1, #0xe6c0
    cmp r0, r1
    bne .Lother
    ldrh r0, [r3, #4]
    movw r1, #0x5044
    cmp r0, r1
    bne .Lother
    ldr r0, =0x20000e70
    ldrb r0, [r0]
    cmp r0, #1
    bne .Lstall
    ldrh r2, [r3, #6]
    ldrh r0, [r3, #2]
    cbz r0, .Lidentity
    cmp r0, #8
    beq .Lsize
    cmp r0, #14
    bne .Lstall
.Lsize:
    cmp r2, #24
    bne .Lstall
    ldr r1, =PANEL_RAM
    ldrh r3, [r1, #24]
    cbnz r3, .Lsnapshot
    strb r0, [r1, #24]
.Lsnapshot:
    ldr r3, [r1]
    cbnz r3, .Lreply
    adr r1, .Lempty
    b .Lreply
.Lidentity:
    cmp r2, #4
    bne .Lstall
    adr r1, .Lsignature
.Lreply:
    ldr r3, =0x20002620
    str r1, [r3, #0x4c]
    str r2, [r3, #0x50]
    movs r0, #0
    tail 0x8a38
.Lother:
    tail 0xae40
.Lstall:
    tail 0x8bd6
.balign 4
.Lsignature: .ascii "KTP1"
.Lempty: .space 24
.ltorg
