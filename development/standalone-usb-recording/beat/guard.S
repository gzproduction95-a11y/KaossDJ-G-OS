.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
entry:
    ldr r2, =0x20004a40
    ldr r2, [r2]
    cmp r2, #1
    bne old
    ldr r2, =0x20000e70
    ldrb r2, [r2]
    cbnz r2, old
    uxtb r2, r0
    cbnz r2, old
    ldr pc, =PANEL_ENTRY
.ltorg
.org 0x28
old:
    push {r4,r5,r6,lr}
    mov r6,r0
    b.w entry + (0x7784-GUARD)
