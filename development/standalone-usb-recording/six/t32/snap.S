.syntax unified
.cpu cortex-m4
.thumb
.text
/* Only the automatic Tap+Deck release calls these two helpers.
   Both fit behind T3's replacement handlers in the old NVIC slots. */
.thumb_func
round_tenth:
    /* Hundredths in r0. Half-up to a multiple of ten. */
    movs r2,#10
    adds r3,r0,#5
    udiv r3,r3,r2
    muls r3,r2
    cmp r3,r0
    bx lr
.org 0xdc8e-0xdc24
write:
    ldr r1,=0x20000e94
    strh r0,[r1]
    b.w round_tenth+(0x6c7a-0xdc24)
.ltorg
.org 0xfa88-0xdc24
commit:
    ldr r0,[r4,#32]
    cbz r0,done
    ldrb r1,[r5,#3]
    cmp r1,#1
    beq done
    ldrh r1,[r5,#-8]
    cbnz r1,done
    bl round_tenth
    it ne
    movne r0,r3
    bl write
    bl round_tenth+(0xa440-0xdc24)
done:
    add sp,#4
    pop {r4-r7,pc}
