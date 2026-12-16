/* T5.2 hold feedback, 4-frame callbacks at 48 kHz.
 * No rendering, waiting, or sending to the DSP inside the DMA ISR. */
.syntax unified
.cpu cortex-m4
.thumb
.text
base:
.space 2
set_blink:
.space 0xa440-0xa3ce
.thumb_func
display:
    push {r4-r6,lr}
    ldr r4,[pc,#0x2b8]
    ldr r0,[pc,#0x318]
    ldrh r6,[r0]
    movw r1,#0xfaab
    cmp lr,r1
    bne manual
    ldr r0,minute
    add.w r0,r0,r6,lsr #1
    udiv r2,r0,r6
    subs r0,r2,#1
    lsrs r1,r2,#2
    adds r2,r1,#1
    movs r3,#0
    b show
manual:
    movw r3,#5000
    movs r0,#0
    mov r2,r0
    subs r1,r0,#1
show:
    str r3,[r4,#4]
    movs r3,#1
    strb r3,[r4]
    bl set_blink
    movs r4,#10
    mov.w r5,#0x8000
    movw r0,#9995
    cmp r6,r0
    blo tenths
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
/* One final decision per chord. Wait past the second signed
 * result window at 47315..47346 instead of committing the draft. */
held:
    ldrb r0,[r4,#1]
    cbnz r0,wait_more
    ldr r0,[r4,#4]
    cmp.w r0,#47360
    blo wait_more
    strb r6,[r4,#1]
    b.w display+(0xfa88-0xa440)
wait_more:
    pop {r3-r7,pc}
fixed_tail:
    movs r1,#80
    b.n set_blink
.org 0xa4da-0xa3cc
.org 0xa7f8-0xa3cc
expiry:
    /* The only caller 0xa836 has r0 = decremented timeout. */
    cbz r0,restore
    cmp.w r0,#1200
    bne.n timer_return
    /* Suppress manual Tap's closing flash while waiting for BTT. */
    ldrb.w r1,[r4,#0x924]
    cbnz r1,timer_return
fixed:
    movs r0,#200
    mov r2,r0
    b.n fixed_tail
restore:
    b.w display+(0x601c-0xa440)
.org 0xa810-0xa3cc
minute: .word 6000000
.org 0xa814-0xa3cc
.org 0xa856-0xa3cc
timer_return:
.org 0xdc10-0xa3cc
tap_display:
    /* Tap-up after a combo must not restart the manual BPM display.
       Plain Tap-down enters at 0xdc10 with r2 a RAM pointer. */
    cmp r2,#2
    beq no_redraw
    b.n scale_display
no_redraw:
    pop {r4-r7,pc}
.org 0xdc18-0xa3cc
.org 0xdc70-0xa3cc
scale_display:
.org 0xe164-0xa3cc
panel:
    push {r3-r7,lr}
    ldr r4,state
    sub.w r5,r4,#144
    ldrb r6,[r4]
    ldrb r0,[r5,#28]
    cmp r0,#2
    bne finish
    ldrb r0,[r5,#1]
    lsls r0,r0,#30
    beq finish
    cbz r6,choose
    b.w held
choose:
    lsls r0,r0,#1
    asrs r0,r0,#31
    adds r6,r0,#2
    b.n start_chord
finish:
    cbnz r6,stop
    pop {r3-r7,pc}
.org 0xe18c-0xa3cc
state: .word 0x20003200
.org 0xe196-0xa3cc
start_chord:
.org 0xe1b4-0xa3cc
stop:
    strb r4,[r4]  /* low byte of 0x20003200 is zero */
    movs r1,#0x56
    bl panel+(0xe1e4-0xe164)
    bl panel+(0x601c-0xe164)
    pop {r3-r7,pc}
.org 0xe1c2-0xa3cc
