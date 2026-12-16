.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
base:
    ldr r2,=0x200049f0
    ldr r0,[r2]
    cmp r0,#1
    bne native
    ldr r0,[r2,#80]
    cmp r0,#1
    bne native
    ldrb r0,[r2,#-51]
    cbz r0,native
    subs r0,#1
    push {r4-r6,lr}
    b.w base+(0xa56e-0xe270)
native:
    b.w base+(0xa566-0xe270)
.org 36
    cmp r0,#18
    bhi 1f
    b.w base+(0xf24c-0xe270)
1:  ldr r1,=0x200049f0
    ldr r1,[r1]
    cmp r1,#1
    beq 2f
    b.w base+(0xf274-0xe270)
2:  ldr pc,=EXTENSION
.ltorg
