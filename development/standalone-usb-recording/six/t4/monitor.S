/* Only named 40-byte snapshots in the active Standalone runtime.
   Reading page 1 schedules one B6 78 7F in foreground. No UART in USB ISR. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
entry:
 ldr r0,=0x20002698
 ldrh r1,[r0]
 movw r2,#0xe7c0
 cmp r1,r2
 bne other
 ldr r1,=0x20004a40
 ldr r1,[r1]
 cmp r1,#1
 bne other
 ldr r1,=0x20004338
 ldrb r1,[r1]
 cmp r1,#1
 bne stall
 ldr r1,=0x20000e70
 ldrb r1,[r1]
 cbnz r1,stall
 ldr r1,[r0,#4]
 ldr r2,=0x00283400
 cmp r1,r2
 bne stall
 ldrh r0,[r0,#2]
 cmp r0,#18
 bhi stall
 adr r1,identity
 cbz r0,reply
 cmp r0,#1
 bne page
 ldr r2,=0x20003228
 strb r0,[r2]
page:
 adds r1,#2
 ldrh.w r1,[r1,r0,lsl #1]
 add.w r1,r1,#0x20000000
reply:
 movs r2,#40
 ldr r3,=0x20002620
 str r1,[r3,#0x4c]
 str r2,[r3,#0x50]
 movs r0,#0
 b.w entry+(0x8a38-0xf21c)
other:
 b.w entry+(0xead4-0xf21c)
stall:
 b.w entry+(0x8bd6-0xf21c)
.ltorg
identity:
  .ascii "KD"
offsets:
 .ascii "T4"
 .hword 0x4a00,0x4a00,0x4a34,0x315c,0x3200,0x0e70,0x2b4c
 .hword 0x041a,0x0540,0x0666,0x1cac,0x1c8c,0x1c6c,0x1c4c
 .hword 0x1ccc,0x1cec,0x1d0c,0x1d2c
.org 0xa0
service:
 ldr r0,=0x20003228
 ldrb r1,[r0]
 cbz r1,done
 movs r1,#0
 strb r1,[r0]
 push {r3,lr}
 movs r0,#0x78
 movs r1,#0x7f
 bl entry+(0x5d66-0xf21c)
 pop.w {r3,lr}
done:
 b.w entry+(0xe164-0xf21c)
.ltorg
