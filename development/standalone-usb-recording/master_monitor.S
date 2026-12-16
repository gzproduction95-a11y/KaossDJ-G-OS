/* KDP8 R3. One vendor IN operation in normal Standalone. No host address,
   no streaming code changes. The existing A+B dispatcher takes precedence. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
monitor:
    ldr r0, =0x20002698
    ldrh r1,[r0]
    movw r2,#0xe7c0
    cmp r1,r2
    bne .Lother
    ldrb.w r1,[r0,#0x490]
    lsls r1,#28
    bmi .Lother
    ldr r1,=0x20004338
    ldrb r1,[r1]
    cmp r1,#1
    bne .Lstall
#ifdef R6_RAW_PAGES
    ldr r1,=0x20000e70
    ldrb r1,[r1]
    cmp r1,#0
    bne .Lstall
#endif
    ldrh r1,[r0,#4]
    cmp.w r1,#0x3300
    bne .Lstall
    ldrh r1,[r0,#2]
#ifdef DUPLEX_AUDIO_PAGES
    cmp r1,#26
#elif defined(R6_RAW_PAGES)
    cmp r1,#22
#else
    cmp r1,#11
#endif
    bhi .Lstall
    adr r2,.Lpages
#ifdef R8_COMPACT_PAGES
    ldrh r3,[r0,#6]
    movs r0,#32
    cmp r1,#12
    bhs .Lsize
    adr r0,.Lsizes
    ldrb r0,[r0,r1]
.Lsize:
    cmp r3,r0
    bne .Lstall
    ldrh.w r0,[r2,r1,lsl #1]
#else
    add r2,r2,r1,lsl #2
    ldrh r3,[r0,#6]
    ldrh r0,[r2,#2]
    cmp r3,r0
    bne .Lstall
    ldrh r0,[r2]
#endif
    add r0,r0,#0x20000000
    cbnz r1,.Lreply
#ifdef R7_FLASH_SIGNATURE
    adr r0,.Lsignature
#else
    /* First 32 bytes at seven fixed points. Collapse to activity bits.
       SSI halfwords carry two framing bits. Other three are PCM24 slots. */
    push {r4-r7}
#ifdef R6_RAW_PAGES
    ldr r1,=0x3652444b
    str r1,[r0]
    movs r1,#0
    str r1,[r0,#4]
    str r1,[r0,#8]
#else
    ldr r1,=0x3352444b
    str r1,[r0]
    movs r1,#0
    str r1,[r0,#8]
    adr r2,.Lbuffers
.Lgroup:
    ldrh r4,[r2],#2
    add r4,r4,#0x20000000
    movs r5,#16
    movs r6,#0
.Lsample:
    ldrh r7,[r4],#2
    orrs r6,r7
    subs r5,#1
    bne .Lsample
    cmp r1,#4
    it lo
    biclo r6,r6,#0xc000
    cmp r6,#0
    it ne
    movne r6,#1
    adds r1,#1
    adds r7,r0,r1
    strb r6,[r7,#3]
    cmp r1,#7
    bne .Lgroup
#endif
    pop {r4-r7}
#endif
.Lreply:
    mov r1,r0
    mov r2,r3
    ldr r3,=0x20002620
    str r1,[r3,#0x4c]
    str r2,[r3,#0x50]
    movs r0,#0
#ifndef MONITOR_ADDRESS
#define MONITOR_ADDRESS 0xf1fc
#endif
    b.w monitor + (0x8a39 - 1 - MONITOR_ADDRESS)
.Lother:
    b.w monitor + (0xea0d - 1 - MONITOR_ADDRESS)
.Lstall:
    b.w monitor + (0x8bd7 - 1 - MONITOR_ADDRESS)
.ltorg
.Lpages:
#ifdef R8_COMPACT_PAGES
    .hword 0,0x4a00,0x4a3c,0x0400,0x1c24,0x1c08,0x2988,0x2a2e
    .hword 0x4348,0x4364,0x0e70,0x1c30,0x1cac,0x1c8c,0x1c6c,0x1c4c
    .hword 0x1ccc,0x1cec,0x1d0c,0x1d2c,0x041a,0x0540,0x0666
#ifdef DUPLEX_AUDIO_PAGES
    /* Playback queue and the first 32 bytes of each 588-byte OUT slot. */
    .hword 0x2b4c,0x078c,0x09d8,0x0c24
#endif
.balign 4
.Lsizes:
#ifdef R9_PROBE_PAGES
    .byte 4
#else
    .byte 12
#endif
    .byte 60,32,16,4,4,4,4,1,4,1,8
#else
    .hword 0x4ff4,12, 0x4a00,60, 0x4a3c,32, 0x0400,16
    .hword 0x1c24,4, 0x1c08,4, 0x2988,4, 0x2a2e,4
    .hword 0x4348,1, 0x4364,4, 0x0e70,1, 0x1c30,8
#ifdef R6_RAW_PAGES
    /* Two DMA banks per SSI direction and the three USB record buffers. */
    .hword 0x1cac,32, 0x1c8c,32, 0x1c6c,32, 0x1c4c,32
    .hword 0x1ccc,32, 0x1cec,32, 0x1d0c,32, 0x1d2c,32
    .hword 0x041a,32, 0x0540,32, 0x0666,32
#else
.Lbuffers:
    .hword 0x1c8c,0x1c4c,0x1ccc,0x1d0c,0x041a,0x0540,0x0666
#endif
#endif
.balign 4
#ifdef R7_FLASH_SIGNATURE
.Lsignature:
#ifdef R9_PROBE_PAGES
    .ascii "KDR9"
#else
#ifdef R8_COMPACT_PAGES
    .ascii "KDR8"
#else
    .ascii "KDR7"
#endif
    .word 0,0
#endif
#endif
