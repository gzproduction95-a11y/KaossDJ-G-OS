.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
base:
 ldr r0,=0x20003200
 ldrb r1,[r0]
 cbz r1,off
 ldr r3,=0x20004a00
 ldrb r2,[r3,#4]
 cmp r2,#3
 blo raw
 ldrb r2,[r3,#52]
 cbnz r2,off
 ldr r2,=0x20004347
 ldrb r2,[r2]
 cmp r2,#2
 bne live
 ldrb r2,[r0,#1]
 tst r2,r1
 bne digital
live:
 cmp r1,#1
 bne raw
 b.w base+(0xf21c+0x32-0xdfbc)
raw:
 b.w base+(0xfaac-0xdfbc)
off:
 bx lr
.ltorg
.org 0x174
digital:
 ldr r2,=0x20002b4c
 ldr r3,[r2,#8]
 and r3,r3,#127
 add r3,r3,r3,lsl #1
 add r2,r2,r3,lsl #2
 ldrb r3,[r0,#2]
 add r2,r2,r1,lsl #2
 cmp r3,#6
 beq half
 add r2,r2,r1,lsl #1
 adds r2,#10
 b.w base+(0xf21c+0xa-0xdfbc)
half:
 adds r2,#12
 b.w base+(0xf21c+0x14-0xdfbc)
.ltorg
