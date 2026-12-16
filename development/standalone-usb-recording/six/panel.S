.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
panel:
 push {r4-r7,lr}
 sub sp,#4
 ldr r4,=0x20003200
 sub.w r5,r4,#144
 ldrb r6,[r4]
 ldrb r0,[r5,#28]
 cmp r0,#2
 bne finish
 ldrb r0,[r5,#1]
 ands r0,r0,#3
 beq finish
 cmp r6,#0
 bne update
 b start
finish:
 cbz r6,done
 b stop
done:
 add sp,#4
 pop {r4-r7,pc}
.ltorg
.org 0x32
start:
 movs r1,#0
 mov r2,r4
 movs r3,#10
clear:
 stmia r2!,{r1}
 subs r3,#1
 bne clear
 ands r0,r0,#1
 it eq
 moveq r0,#2
 mov r6,r0
 ldr r7,=0x20005967
 ldrb r7,[r7]
 strb r7,[r4,#2]
 movs r1,#0x52
 bl command
 b update
.ltorg
.org 0x62
stop:
 movs r0,#0
 strb r0,[r4]
 movs r1,#0x53
 bl command
 b commit
command:
 cmp r6,#1
 bne ret
 movs r0,#0x78
 b.w panel+(0x5d66-0xe164)
ret:
 bx lr
update:
 ldrb r0,[r5]
 strb r0,[r4,#1]
 strb r6,[r4]
 b done
commit:
 b.w panel+(0xfa88-0xe164)
