.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
extension:
    cmp r0,#0x8000
    bhs assign
    subs r0,#19
    cmp r0,#(end-pages)/2-1
    bhi reject
    adr r1,pages
    ldrh.w r1,[r1,r0,lsl #1]
    add.w r1,r1,#0x20000000
reply:
    ldr pc,=0xf263
assign:
    /* Both physical Shift switches, idle, one volatile slot only. */
    ldr r1,=0x200049bc
    ldrb r2,[r1]
    cbnz r2,reject
    ldrh r2,[r1,#44]
    cbnz r2,reject
    ldrb r2,[r1,#50]
    cbnz r2,reject
    ldr r2,=0x20001ba4
    ldr r2,[r2]
    tst r2,#2
    beq reject
    tst r2,#0x4000000
    beq reject
    lsrs r2,r0,#8
    subs r2,#128
    cmp r2,#13
    bhi reject
    uxtb r0,r0
    cmp r0,#86
    bhi reject
    cbnz r0,apply
    cmp r2,#8
    blo reject
apply:
    adds r2,#4
    strb r0,[r1,r2]
    b reply
reject:
    ldr pc,=0xf275
.ltorg
pages:
    .hword 0x49bc,0x49c8,0x28dc,0x1ba4,0x1bbc,0x1bd8,0x2a2e,0x2988
    .hword 0x4350,0x0e98,0x0f00,0x3170,0x3228,0x1d54,0x2b24,0x4a08
end:
