/* Native preset glyphs and timer. Display modes 8 and 9 distinguish Deck A/B. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
refresh:
    ldr.w r1,state
    ldrb r0,[r1]
    subs r0,#8
    cmp r0,#1
    bls .Lreturn
    b.w refresh+(0xa566-0xe328)
.Lreturn:
    bx lr

.org 0xe340-0xe328
.thumb_func
blank_now:
    adds r0,r4,#8
    bl blank_now+(0xa7b2-0xe340)
    pop {r4-r6,pc}

.org 0xe354-0xe328
.thumb_func
poll:
    mvn.w r0,#255
    bl poll+(0xef30-0xe354)  /* Existing checked panel entry. */
    pop {r3,pc}

.org 0xeb44-0xe328
.thumb_func
tick:
    push {r3,lr}
    bl tick+(0xa818-0xeb44)
    ldr r1,[pc,#0x3f4]     /* 0xef40, panel-ready address in the event guard. */
    ldr r1,[r1]
    cmp r1,#1
    beq.w poll
    pop {r3,pc}

.org 0xf1f4-0xe328
.thumb_func
assignment:
    push {r4-r6,lr}
    mov r5,r0
    bl assignment+(0xa566-0xf1f4)
    ldr r4,state
    adds r5,#8
    strb r5,[r4]
    /* Blank immediately, light at 125, 375 and 625 ms, then hold lit. */
    movw r1,#625
    str r1,[r4,#4]
    movs r0,#249
    movs r1,#125
    movs r2,#126
    bl assignment+(0xa3ce-0xf1f4)
    b.w blank_now
.balign 4
state: .word 0x200028dc
