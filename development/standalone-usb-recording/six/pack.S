.syntax unified
.cpu cortex-m4
.thumb
.text
/* r0 playback*, r1 read counter, r2 deck mask. 4x12 bytes in each block.
   Hold gain for analog A. The native MCU scales the actual B source.
   L/R headphone words stay separate from the gain processing. */
.thumb_func
six:
 push {r3-r7,lr}
 sub sp,#16
 mov r4,r2
 ldr r5,=0x20001d4c
 movs r6,#0
 ldrb r7,[r0,#8]
1:
 movs r2,#0
 movs r3,#0
 mov r12,r3
 cbz r7,2f
 and r2,r1,#127
 add r2,r2,r2,lsl #1
 add r2,r0,r2,lsl #2
 ldr r12,[r2,#20]
 ldr r3,[r2,#16]
 ldr r2,[r2,#12]
 adds r1,#1
2:
 str r12,[sp,r6,lsl #2]
 lsls r7,r2,#16
 str r7,[r5]
 ldrb r7,[r0,#8]
 lsrs r2,#16
 lsls r2,#16
 str r2,[r5,#4]
3:
 tst r4,#2
 beq 4f
 lsls r2,r3,#16
 str r2,[r5,#8]
 lsrs r3,#16
 lsls r3,#16
 str r3,[r5,#12]
4:
 adds r5,#16
 adds r6,#1
 cmp r6,#4
 bne 1b
 str r1,[r0,#4]
 bl six + (0x8100 - 0xfb5c)
 ldr r7,=0x20002a2e
 ldrh r7,[r7]
 lsls r4,#31
 lsrs r4,#31
 adds r4,#1
 movs r6,#0
5:
 cmp r4,#1
 itt eq
 strheq r7,[r5,#2]
 strheq r7,[r5,#6]
 pop {r2}
 uxth r0,r2
 lsrs r0,#2
 strb r0,[r5,#9]
 lsrs r0,#6
 bfi r0,r6,#0,#2
 strb r0,[r5,#1]
 lsrs r0,r2,#16
 lsrs r0,#2
 strb r0,[r5,#13]
 lsrs r0,#6
 eor r1,r6,r4
 bfi r0,r1,#0,#2
 strb r0,[r5,#5]
 adds r5,#16
 adds r6,#1
 cmp r6,#4
 bne 5b
 movs r0,#1
 pop {r3-r7,pc}
.ltorg
