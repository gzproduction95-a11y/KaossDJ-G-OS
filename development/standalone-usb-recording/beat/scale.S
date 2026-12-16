.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
interval:
    ldr r1,[r4,#12]
    str r2,[r4,#12]
    subs r3,r1,r2
    it mi
    rsbmi r3,r3,#0
    cmp.w r3,r2,lsr #3
    bhi divide
    adds r2,r1
    lsrs r2,#1
divide:
    movw r0,#0x3600
    movt r0,#0x16e
    udiv r0,r0,r2
apply:
    cbnz r7,display
    sub.w r1,r0,#4000
    movw r2,#26000
    cmp r1,r2
    bhi display
    strh r0,[r6]
    sub sp,#4
    bl interval + (0x6c7a - 0xdc38)
    add sp,#4
display:
    pop.w {r4-r7,lr}
    b.w interval + (0xa440 - 0xdc38)
.org 0x40
scale:
    ldr r0,[r4,#8]
    cmp r0,#1
    bne display
    movs r0,#2
    str r0,[r4,#8]
    ldrh r0,[r6]
    cmp r1,#1
    ite eq
    lsleq r0,r0,#1
    lsrne r0,r0,#1
    b apply
