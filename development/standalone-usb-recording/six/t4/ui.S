/* Enter only on the positive step of the effect dial in program 52.
   The remainder of the original selection / display routine still runs.
   E26C and E290 retain jump stubs to byte-identical IPL implementations. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
plus:
 cmp r0,#51
 bne normal
 ldrb.w r1,[r5,#0xd35]
 lsrs r1,#1
 bcc normal
 ldrb r1,[r5]
 cbnz r1,normal
 ldr r1,ready
 ldr r1,[r1]
 cmp r1,#1
 beq select
normal:
 adds r0,#1
 b.w plus+(0x6d28-0xe270)
.ltorg
.org 0x24
select:
 ldr r1,=0x20003171
 ldrb r2,[r1]
 orr r2,r2,#4
 strb r2,[r1]
 movs r0,#0x78
 movs r1,#0x7e
 bl plus+(0x5d66-0xe270)
 movs r0,#74
 b.w plus+(0x6d28-0xe270)
.ltorg
ready: .word 0x20004a40
