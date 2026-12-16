.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
meter:
 ldr r0, state
 ldrb r1,[r0]
 cbz r1,idle
 ldr r1,[r0,#4]
 adds r1,#1
 str r1,[r0,#4]
 /* Ignore echoes, previous attempts and traffic before the first estimate. */
 ldr r2,=0x20001d55
 ldrb r1,[r2]
 ldrb r2,[r2,#4]
 and r2,#15
 bfi r2,r1,#4,#4
 ldr r1,[r0,#8]
 orr r2,r2,r1,lsl #8
 str r2,[r0,#8]
 eor r1,r2,r2,lsr #16
 uxth r1,r1
 movw r3,#0xa55a
 cmp r1,r3
 beq report
leave:
 bx lr
idle:
#ifdef IDLE
 b.w meter+(IDLE-0xdfbc)
#else
 bx lr
 nop
#endif
.ltorg
.org 0xe130-0xdfbc
report:
 lsrs r2,r2,#16
 movw r3,#6500
 cmp r2,r3
 blo discard
 movw r3,#20500
 cmp r2,r3
 bhi discard
 /* Require the exact same signed packet twice, four callbacks apart. */
 ldr r3,[r0,#20]
 ldr r1,[r0,#4]
 cmp.w r1,#32768
 blo discard
 str r1,[r0,#20]
 subs r1,r3
 ldr r3,[r0,#16]
 str r2,[r0,#16]
 cmp r3,r2
 bne discard
 cmp r1,#4
 bne discard
 str r2,[r0,#32]
discard:
 bx lr
.org 0xe164-0xdfbc
panel:
 push {r3-r7,lr}
 ldr r4, state
 sub.w r5,r4,#144
 ldrb r6,[r4]
 ldrb r0,[r5,#28]
 cmp r0,#2
 bne finish
 ldrb r0,[r5,#1]
 ands r0,r0,#3
 beq finish
 cbnz r6,done
 movs r6,#1
 tst r0,r6
 it eq
 moveq r6,#2
 b start
finish:
 cbnz r6,stop
done:
 pop {r3-r7,pc}
.balign 4
state: .word 0x20003200
.ltorg
.org 0xe196-0xdfbc
start:
 movs r1,#0
 movs r2,#36
clear:
 str r1,[r4,r2]
 subs r2,#4
 bpl clear
 /* Require a recent sequence of taps. r5+20 is the current press tick. */
 ldr r0,[r5,#32]
 cbz r0,route
 ldr r0,[r5,#20]
 ldr r2,[r5,#24]
 subs r0,r2
 cmp.w r0,#12288
 bhs route
 b hint
stop:
 movs r0,#0
 strb r0,[r4]
 movs r1,#0x56
 bl command
 b.w meter+(0xfa88-0xdfbc)
.org 0xe1c6-0xdfbc
route:
 adds r1,r6,#0x51
 ldrb r7,[r5]
 tst r6,r7
 beq send
 ldr r0,=0x20004347
 ldrb r0,[r0]
 cmp r0,#2
 bne send
 adds r1,#2
send:
 str r1,[r4,#36]
 strb r6,[r4]
 bl command
 b done
command:
 movs r0,#0x78
 b.w meter+(0x5d66-0xdfbc)
.ltorg
.org 0xfaac-0xdfbc
hint:
 ldr r0,=0x20000e94
 ldrh r0,[r0]
 adds r0,#200
 mov.w r1,#400
 udiv r1,r0,r1
 subs r1,#15
 cmp r1,#37
 bhi.w route
 adds r1,#0x58
 str r1,[r4,#12]
 bl command
 b.w route
.ltorg
