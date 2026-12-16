.syntax unified
.cpu cortex-m4
.thumb
.text
/* On Tap and encoder events: r0=key, r1=value, r2=scratch,
   r3=external clock locked. Preserve the return address for tail calls. */
.thumb_func
tap:
    push {r4-r7,lr}
    mov r4,r2
    mov r7,r3
    ldr r5,=0x20004364
    ldr r5,[r5]
    ldr r6,=0x20000e94
    cmp r0,#6
    beq scale
    cbz r1,released
    str r5,[r4]
    movs r0,#1
    str r0,[r4,#8]
    b display
released:
    ldr r0,[r4]
    subs r5,r0
    ldr r2,[r4,#8]
    movs r1,#0
    str r1,[r4,#8]
    cmp r2,#1
    bne reset
    cmp.w r5,#1328
    bhs reset
    ldr r2,[r4,#4]
    str r0,[r4,#4]
    cbz r2,display
    subs r2,r0,r2
    cbz r2,display
    b.w tap + (0xdc38 - 0xdbd0)
reset:
    str r1,[r4,#4]
    str r1,[r4,#12]
display:
    pop.w {r4-r7,lr}
    b.w tap + (0xa440 - 0xdbd0)
scale:
    b.w tap + (0xdc38 + 0x40 - 0xdbd0)
.ltorg
