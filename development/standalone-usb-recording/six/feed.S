.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
feed:
 push {r3-r7,lr}
 mov r4,r0
 ldr r5,=0x301000
#if FIELD
 ldr r6,=0x20002b5c
#else
 ldr r6,=0x20001d4c
#endif
 movw r7,#0xdfbd
1:
 ldm r5!,{r0-r3}
 stm r6,{r0-r3}
 blx r7
 subs r4,#1
 bne 1b
 pop {r3-r7,pc}
.ltorg
