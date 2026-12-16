/* T5.6 SRAM extension. State, runtime, then cold-only init. No polling loop in tick.
   Page 35: record[24], state, next bank, word index, delay, watchdog, DID0, reserved.
   state 0=unsupported, 1=verified, 2=writing, 3=fault, 4=foreign, 5=defaults. */
.syntax unified
.cpu cortex-m4
.thumb
.text
state:
    .word 0x315a474b
    .space 36
.thumb_func
tick:
    push {r4-r7,lr}
    adr r4,state
    ldr r5,=0x400af000
    ldrb r0,[r4,#24]
    cmp r0,#2
    beq progress
    cmp r0,#1
    beq check
    cmp r0,#5
    bne done
check:
    ldr r6,=0x200049bc
    movs r3,#17
compare:
    ldrb r1,[r6,r3]
    ldrb r2,[r4,r3]
    cmp r1,r2
    bne changed
    subs r3,#1
    cmp r3,#3
    bhi compare
    movs r0,#0
    strb r0,[r4,#27]
    b done
changed:
    ldrb r0,[r4,#27]
    adds r0,#1
    strb r0,[r4,#27]
    cmp r0,#4
    blo done
    movs r0,#2
    strb r0,[r4,#24]
    movs r0,#0
    strh r0,[r4,#26]
    str r0,[r4,#28]
    ldrh r1,[r4,#18]
    adds r1,#1
    strh r1,[r4,#18]
    movs r1,#17
copy:
    ldrb r2,[r6,r1]
    strb r2,[r4,r1]
    subs r1,#1
    cmp r1,#3
    bhi copy
    mov r0,r4
    bl checksum
    str r0,[r4,#20]
done:
    pop {r4-r7,pc}
fault:
    movs r0,#3
    strb r0,[r4,#24]
    b done
progress:
    ldr r1,[r4,#28]
    adds r1,#1
    str r1,[r4,#28]
    cmp r1,#250
    bhi fault
    ldr r0,[r5,#24]
    tst r0,#1
    bne done
    tst r0,#0x30
    bne fault
    ldr r1,[r5,#28]
    tst r1,#12
    bne fault
    ldrb r6,[r4,#25]
    cmp r6,#28
    beq selected
    cmp r6,#30
    bne fault
selected:
    str r6,[r5,#4]
    ldr r0,[r5,#4]
    cmp r0,r6
    bne fault
    ldrb r7,[r4,#26]
    cmp r7,#6
    bhi fault
    cbz r7,issue
    subs r0,r7,#1
    str r0,[r5,#8]
    ldr r1,[r5,#16]
    ldr r2,[r4,r0,lsl #2]
    cmp r1,r2
    bne fault
    cmp r7,#6
    blo issue
    eor r6,r6,#2
    strb r6,[r4,#25]
    movs r0,#1
    strb r0,[r4,#24]
    b done
issue:
    str r7,[r5,#8]
    ldr r1,[r5,#16]
    ldr r2,[r4,r7,lsl #2]
    cmp r1,r2
    beq skip
    str r2,[r5,#16]
skip:
    adds r7,#1
    strb r7,[r4,#26]
    b done
.ltorg
.thumb_func
checksum:
    push {r4,lr}
    movs r1,#20
    movs r2,#0
    mvns r2,r2
    ldr r4,=0xedb88320
1:  ldrb r3,[r0],#1
    eors r2,r3
    movs r3,#8
2:  lsrs r2,r2,#1
    it cs
    eorcs r2,r4
    subs r3,#1
    bne 2b
    subs r1,#1
    bne 1b
    mvns r0,r2
    pop {r4,pc}
.ltorg
.balign 4
.word 0x36494e49
.thumb_func
cold:
    push {r4-r7,lr}
    sub sp,#28
    adr r4,state
    ldr r5,=0x400af000
    ldr r6,=0x400fe000
    ldr r0,[r6]
    str r0,[r4,#32]
    ubfx r1,r0,#0,#24
    ldr r2,=0x50102
    cmp r1,r2
    bne publish
    ldr r0,[r6,#0x658]
    cmp r0,#0
    bne foreign
    movs r1,#1
    str r1,[r6,#0x658]
    bl ready
    movs r1,#1
    str r1,[r6,#0x558]
    dsb
    movs r1,#0
    str r1,[r6,#0x558]
    bl ready
    ldr r1,[r5]
    ldr r2,=0x00200200
    cmp r1,r2
    bne error
    movs r0,#5
    strb r0,[r4,#24]
    movs r0,#28
    strb r0,[r4,#25]
    movs r6,#28
    movs r7,#0
    b readbank
foreign:
    movs r0,#4
    b mark
error:
    movs r0,#3
mark:
    strb r0,[r4,#24]
publish:
    add sp,#28
    pop {r4-r7,lr}
    movs r0,#1
    str r0,[r8]
    bx lr
ready:
    movs r2,#16
1:  subs r2,#1
    bne 1b
    movw r2,#48000
2:  subs r2,#1
    beq error
    ldr r0,[r6,#0xa58]
    lsls r0,r0,#31
    bpl 2b
    ldr r0,[r5,#24]
    lsls r0,r0,#31
    bmi 2b
    ldr r0,[r5,#28]
    tst r0,#12
    bne error
    bx lr
.ltorg
readbank:
    str r6,[r5,#4]
    ldr r0,[r5,#4]
    cmp r0,r6
    bne error
    movs r0,#0
    movs r3,#0
    mov r2,sp
readword:
    str r0,[r5,#8]
    ldr r1,[r5,#16]
    cmp r0,#6
    it lo
    strlo r1,[r2,r0,lsl #2]
    adds r1,#1
    beq next
    cmp r0,#6
    bhs occupied
    movs r3,#1
next:
    adds r0,#1
    cmp r0,#16
    blo readword
    cbz r3,advance
    ldr r0,[sp]
    ldr r1,[r4]
    cmp r0,r1
    bne occupied
    mov r0,sp
    bl checksum
    ldr r1,[sp,#20]
    cmp r0,r1
    bne advance
    mov r2,sp
    movs r0,#4
valid:
    ldrb r1,[r2,r0]
    cmp r1,#86
    bhi advance
    cmp r0,#12
    bhs button
    cbz r1,advance
button:
    adds r0,#1
    cmp r0,#18
    blo valid
    ldrb r0,[r4,#24]
    cmp r0,#1
    bne take
    ldrh r0,[r2,#18]
    ldrh r1,[r4,#18]
    subs r0,r1
    lsls r0,r0,#16
    ble advance
take:
    movs r0,#20
1:  ldr r1,[r2,r0]
    str r1,[r4,r0]
    subs r0,#4
    bne 1b
    movs r0,#1
    strb r0,[r4,#24]
    eor r0,r6,#2
    strb r0,[r4,#25]
    b advance
occupied:
    movs r7,#1
advance:
    adds r6,#2
    cmp r6,#30
    bls readbank
    ldr r2,=0x200049bc
    movs r0,#17
    ldrb r1,[r4,#24]
    cmp r1,#1
    bne defaults
restore:
    ldrb r1,[r4,r0]
    strb r1,[r2,r0]
    subs r0,#1
    cmp r0,#3
    bhi restore
    b final
defaults:
    ldrb r1,[r2,r0]
    strb r1,[r4,r0]
    subs r0,#1
    cmp r0,#3
    bhi defaults
final:
    cmp r7,#0
    bne foreign
    b publish
.ltorg
