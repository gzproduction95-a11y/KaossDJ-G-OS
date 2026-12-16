.syntax unified
.cpu cortex-m4
.thumb
.text
.space 2
base:
    push {r1-r7,lr}
    mov r4,r0
    mov r5,r1
    ldr r6,[sp,#32]
    movw r7,#4096
    cbz r5,exit_tx
room:
    ldrh r0,[r6]
    ldrh r1,[r6,#2]
    ldrh r2,[r6,#4]
    subs r0,r0,r1
    subs r0,#1
    it mi
    addmi r0,r2
    cmp r0,r5
    blo pump
write:
    ldrb r1,[r4]
    adds r4,#1
    mov r0,r6
    bl base-0x28
    subs r5,#1
    bne write
pump:
    ldrd r0,r1,[sp,#4]
    mov r2,r6
    bl base+0x68
    cbz r5,irq
    subs r7,#1
    bne room
irq:
    ldrh r0,[r6]
    ldrh r1,[r6,#2]
    cmp r0,r1
    beq exit_tx
    ldr r0,rom
    ldr r0,[r0]
    ldr r2,[r0,#0x44]
    movs r1,#32
    ldr r0,[sp,#4]
    blx r2
exit_tx:
    pop {r1-r7,pc}
.org 0xc7a2-0xc74c
.org 0xc968-0xc74c
rom:
