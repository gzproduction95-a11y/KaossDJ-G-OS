.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
select:
    ldr r1,=0x20001ba8
    ldr r1,[r1]
    lsls r1,#2
    bpl publish
    sub.w r1,r4,#241
    movs r2,#6
    strb r2,[r1]
    movs r2,#63
    strb r2,[r1,#1]
    adds r1,#116
    movs r2,#6
    strb r2,[r1]
    movs r2,#2
    strb r2,[r1,#1]
    movs r2,#16
    strb r2,[r1,#2]
publish:
    movs r0,#1
    str r0,[r8]
    bx lr
.ltorg
