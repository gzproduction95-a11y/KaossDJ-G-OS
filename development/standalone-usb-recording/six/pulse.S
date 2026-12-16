.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
stereo:
 ldrsh r1,[r2,#2]
 ldrsh r2,[r2,#6]
 b absval
.org 0xa
full:
 ldrsh r1,[r2,#1]
 ldrsh r2,[r2,#4]
 b absval
.org 0x14
pair16:
 ldrsh r1,[r2]
 ldrsh r2,[r2,#2]
absval:
 cmp r1,#0
 it mi
 rsbmi r1,r1,#0
 cmp r2,#0
 it mi
 rsbmi r2,r2,#0
 cmp r1,r2
 it lo
 movlo r1,r2
 lsrs r1,#7
 b core
.org 0x32
meterA:
 ldr r2,=0x20001d55
 ldrb r1,[r2]
 ldrb r2,[r2,#4]
 and r2,r2,#15
 bfi r2,r1,#4,#4
 mov r1,r2
core:
 /* magnitude 0..255 in r1. 12000 blocks/s. */
 ldr r2,[r0,#4]
 adds r2,#1
 str r2,[r0,#4]
 ldr r3,[r0,#8]
 sub.w r3,r3,r3,lsr #6
 add r3,r1
 str r3,[r0,#8]
 ldr r1,[r0,#12]
 cmp r3,r1
 bhs rise
 subs r1,#1
 str r1,[r0,#12]
 cmp.w r3,r1,lsr #1
 it lo
 strlo r2,[r0,#36]
 bx lr
rise:
 str r3,[r0,#12]
 cmp r3,#250
 blo quit
 ldr r1,[r0,#36]
 cbz r1,quit
 movs r1,#0
 str r1,[r0,#36]
 ldr r1,[r0,#16]
 cbnz r1,prior
 str r2,[r0,#16]
 bx lr
prior:
 subs r1,r2,r1
 cmp.w r1,#3584
 blo quit
 str r2,[r0,#16]
 cmp.w r1,#10752
 bhi reset
 ldr r3,[r0,#20]
 str r1,[r0,#20]
 subs r3,r1,r3
 it mi
 rsbmi r3,r3,#0
 cmp.w r3,r1,lsr #3
 bhi first
 ldr r1,[r0,#28]
 adds r1,#1
 str r1,[r0,#28]
 subs r3,r1,#3
 cmp r3,#13
 bhi quit
 ldr r3,[r0,#24]
 subs r2,r2,r3
 b.w stereo+(0xfac8-0xf21c)
quit:
 bx lr
reset:
 movs r1,#0
 str r1,[r0,#20]
first:
 b.w stereo+(0xfabc-0xf21c)
.ltorg
