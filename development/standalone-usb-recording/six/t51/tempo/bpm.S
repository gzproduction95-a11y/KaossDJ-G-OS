/* Replace the existing BPM renderer in-place. Values in 1/100 BPM.
 * T5: 0xc042 advances the display every 4 ticks of the 4 kHz counter.
 * State+20 is reload-1, +18 is the blank tail, +22 the initial count.
 * 0xfaA6 is the only BL from the accepted automatic measurement. */
.syntax unified
.cpu cortex-m4
.thumb
.text
    .space 2
set_blink:
    .space 0xa440-0xa3ce
.thumb_func
display:
    push {r4-r6,lr}
    ldr r4, [pc,#0x2b8] /* 0xa6fc */
    ldr r0, [pc,#0x318] /* 0xa760 */
    ldrh r6, [r0]
    cbz r6, manual
    ldr r0, minute
    add.w r0,r0,r6,lsr #1
    udiv r2,r0,r6
    subs r0,r2,#1
    movw r1,#0xfaab
    cmp lr,r1
    beq automatic
    /* A Tap-up refresh may immediately follow a Deck-up commit.
       Do not restart an ongoing confirmation of this same tempo. */
    ldrb r1,[r4]
    cmp r1,#1
    bne manual
    ldrh r1,[r4,#20]
    cmp r1,r0
    bne manual
    pop {r4-r6,pc}
manual:
    movw r3,#5000
    movs r0,#0
    mov r2,r0
    subs r1,r0,#1
    b show
automatic:
    lsls r3,r2,#2
    lsrs r1,r2,#2
show:
    str r3,[r4,#4]
    movs r3,#1
    strb r3,[r4]
    bl display+(0xa3ce-0xa440)
    movs r4,#10
    mov.w r5,#0x8000
    movw r0,#9995
    cmp r6,r0
    blo tenths
    /* Three digits. A trailing point marks a half BPM. */
    movs r5,#0
    movs r0,#50
    adds r6,#25
    udiv r6,r6,r0
    lsrs r6,r6,#1
    it cs
    movcs r5,#128
    b digits
tenths:
    adds r6,#5
    udiv r6,r6,r4
digits:
    /* Three ROR #8 move bit 7 to 15 or bit 15 to 23. */
    movs r3,#3
next_digit:
    udiv r2,r6,r4
    mls r0,r2,r4,r6
    mov r6,r2
    bl display+(0xd652-0xa440)
    ror.w r5,r5,#8
    orr.w r5,r5,r0,lsl #24
    subs r3,#1
    bne next_digit
    mov r0,r5
    bl display+(0xa43c-0xa440)
    pop {r4-r6,pc}
.balign 4
minute: .word 6000000
/* Preserve the stock 200+1 ms expiration for non-auto displays. */
fixed_tail:
    mov r0,r2
    movs r1,#80
    b.n set_blink
.org 0xa7f8-0xa3cc
expiry:
    /* Caller 0xa836 has r4=0x200028dc. */
    ldr r0,[r4,#4]
    cbz r0,restore
    cmp.w r0,#1200
    bne return_lr
    ldrb r0,[r4]
    cmp r0,#1
    bne fixed
    ldrh r0,[r4,#20]
    cbnz r0,return_lr
fixed:
    movs r2,#200
    b.n fixed_tail
restore:
    b.w display+(0x601c-0xa440)
.org 0xa856-0xa3cc
return_lr:
    bx lr
