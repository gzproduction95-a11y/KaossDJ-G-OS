.syntax unified
.cpu cortex-m4
.thumb
.text
/* Only the automatic Tap+Deck release calls these two helpers.
   Both fit behind T3's replacement handlers in the old NVIC slots. */
.thumb_func
quantize:
    /* x is BPM times 100. Rounding to tenths, then grouping
       0..3/4..6/7..9, yields exact boundaries 35 and 65.
       floor((x+35)/100) handles the carry. Its shifted remainder
       >=70 is precisely the original middle range 35..64. */
    movs r2,#100
    adds r0,#35
    udiv r3,r0,r2
    muls r3,r2
    subs r0,r0,r3
    cmp r0,#70
    bx lr
.org 0xdc8e-0xdc24
write:
    ldr r1,=0x20000e94
    strh r0,[r1]
    b.w quantize+(0x6c7a-0xdc24)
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
    bl quantize
    mov r0,r3
    it hs
    addhs r0,#50
    bl write
    bl quantize+(0xa440-0xdc24)
done:
    /* Consume alignment slot into caller-saved r3, restore panel registers. */
    pop {r3-r7,pc}
