.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
base:
 ldr r0,[r4,#32]
 cbz r0,done
 ldrb r1,[r5,#3]
 cmp r1,#1
 beq done
 ldrh r1,[r5,#-8]
 cbnz r1,done
 ldr r1,=0x20000e94
 strh r0,[r1]
 bl base+(0x6c7a-0xfa88)
 bl base+(0xa440-0xfa88)
done:
 add sp,#4
 pop {r4-r7,pc}
.ltorg
.org 0x24
raw:
 ldr r2,=0x20001d44
 add.w r2,r2,r1,lsl #3
 b.w base+(0xf21c-0xfa88)
.ltorg
.org 0x34
first:
 subs r2,r2,r1
 str r2,[r0,#24]
 cbz r1,count
 movs r1,#1
count:
 str r1,[r0,#28]
 bx lr
.org 0x40
calc:
 ldr r3,=72000000
 muls r1,r3
 udiv r1,r1,r2
 str r1,[r0,#32]
 bx lr
.ltorg
