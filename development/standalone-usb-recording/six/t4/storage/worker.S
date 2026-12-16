/* Compact implementation of stock_sector_restore.c, PROVISION_STREAM only.
 * Same single owner, EP0 request format, status and CRC32 per sector and direction.
 * No address is accepted over USB. Only the compiled table may identify a sector.
 * Keep the 256-byte scratch page and register saves 8-byte aligned over ROM calls.
 */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
worker:
    push.w {r4-r9,lr}
    sub sp,#260
    mov r8,r0
    ldr r4,=RECOVERY_STATE
    ldr r0,[r4,#4]
    cmp r0,#10
    bhs .Lreturn
    cbnz r0,.Lmode
    ldr r0,[r4]
    cmp r0,#1
    bne .Lreturn
.Lmode:
    ldr r0,=0x20002400
    ldrb r1,[r0]
    cmp r1,#0x53
    bne .Lbadmode
    ldrb.w r1,[r0,#0x728]
    lsls r1,#28
    bmi .Lbadmode
    ldr r5,[r4,#8]
    cmp r5,#16
    bhs .Lbad
    ldr r1,[r4,#24]
    cmp r1,#PROVISION_LAST
    bhi .Lbad
    ldr r0,=PROVISION_TABLE
    ldrb r7,[r0,r1]
    lsls r7,#12
    ldr r6,=RECOVERY_REFERENCE
    ldr r0,[r4,#4]
    cbnz r0,.Lactive
    movs r0,#1
    str r0,[r4,#4]                /* publish STARTING before releasing request */
    movs r0,#0
    str r0,[r4]
    str r0,[r4,#8]
    str r0,[r4,#12]
    str r0,[r4,#20]
    str r8,[r4,#16]
    ldr r2,[r4,#32]
    cmp r2,#1
    bhi .Lbadcrc
    ldr r1,[r4,#36]
    movw r2,#1025
    cmp r1,r2
    bne .Lbadcrc
    mvns r0,r0
    str r0,[r4,#28]
    mov r1,r6
    mov r2,#4096
    bl .Lcrc
    ldr r1,[r4,#32]
    bl .Lexpected
    beq .Lreturn
.Lbadcrc:
    movs r0,#2
    b .Lfail
.Lbadmode:
    movs r0,#1
    b .Lfail
.Lbad:
    movs r0,#10
.Lfail:
    str r0,[r4,#12]
    movs r0,#11
.Lset:
    str r0,[r4,#4]
.Lreturn:
    add sp,#260
    pop.w {r4-r9,pc}

.Lactive:
    add.w r6,r6,r5,lsl #8
    movw r9,#0xd35f
    cmp r0,#1
    beq .Lwait
    cmp r0,#4
    beq .Lwait
    cmp r0,#7
    bne .Lexecute
.Lwait:
    bl .Lstatus
    lsls r1,r0,#31
    beq .Lready
    ldr r0,[r4,#16]
    rsb r0,r0,r8
    cmp r0,#1000
    blo .Lreturn
    movs r0,#3
    b .Lfail
.Lready:
    cmp r0,#2
    bhi .Lprotection
    bne .Lready2
    bl .Ldisable
    bl .Lstatus
    cmp r0,#0
    bne .Lenable
.Lready2:
    ldr r0,[r4,#4]
    cmp r0,#1
    beq .Lident
    /* ERASE_WAIT -> BLANK_CHECK, PROGRAM_WAIT -> PAGE_CHECK */
    adds r0,#1
    b .Lset
.Lprotection:
    movs r0,#4
    b .Lfail
.Lident:
    mov r0,sp
    movw r3,#0xd7d1
    blx r3
    ldr r0,[sp]
    bic r0,r0,#0xff000000
    ldr r1,=0x1520c2
    cmp r0,r1
    beq .Lsfdp
    movs r0,#5
    b .Lfail
.Lsfdp:
    bl .Lselect
    movs r0,#0x5a
    blx r9
    movs r5,#0
    mov r6,sp
.Lread:
    movs r0,#0
    blx r9
    strb r0,[r6,r5]
    adds r5,#1
    cmp r5,#88                 /* 4 dummy/address bytes + 0x54 */
    blo .Lread
    bl .Ldeselect
    add r0,sp,#4
    adr r1,.Lgeometry
    movs r2,#15
.Lcompare:
    ldmia r0!,{r3}
    ldmia r1!,{r5}
    cmp r3,r5
    bne .Lbadsfdp
    subs r2,#1
    cmp r2,#9                  /* skip words 6..11 */
    it eq
    addeq r0,#24
    cmp r2,#0
    bne .Lcompare
    movs r0,#2
    b .Lset
.Lbadsfdp:
    movs r0,#11
    b .Lfail
.balign 4
.Lgeometry:
    /* Exact SFDP/BFPT words from recovery_geometry.h */
    .word 0x50444653,0xff010100,0x09010000,0xff000030,0x040100c2,0xff000060
    .word 0xff8120e5,0x00ffffff,0xff00ff00,0xff003b08,0xffffffee,0xff00ffff
    .word 0xff00ffff,0xd810200c,0xff00ff00
.ltorg

.Lexecute:
    cmp r0,#3
    beq .Lissue
    add.w r0,r7,r5,lsl #8
    mov r1,#256
    mov r2,sp
    movw r3,#0xd7f5
    blx r3
    /* Compare all pages, accumulate both mismatch and not-erased flags. */
    mov r0,sp
    movs r1,#0
    movs r2,#0
    mov r12,r1
.Lcmp:
    ldrb r3,[r0,r1]
    cmp r3,#255
    it ne
    movne r12,#1
    ldrb.w lr,[r6,r1]
    cmp r3,lr
    it ne
    movne r2,#1
    adds r1,#1
    cmp r1,#256
    blo .Lcmp
    ldr r0,[r4,#4]
    cmp r0,#2
    beq .Lscan
    cmp r0,#5
    beq .Lblank
    cmp r0,#6
    beq .Lcopy
    cmp r0,#8
    beq .Lpage
    cmp r0,#9
    bne .Lbad
    b .Lcheck
.Lscan:
    cbz r2,.Lscan2
    str r2,[r4,#20]
.Lscan2:
    ldr r0,[r4,#32]
    cbnz r0,.Lnext
    ldr r0,[r4,#28]
    mov r1,sp
    mov r2,#256
    bl .Lcrc
    str r0,[r4,#28]
    cmp r5,#15
    bne .Lnext
    movs r1,#1
    bl .Lexpected
    beq .Lnext
    ldr r1,[r4,#20]
    cbz r1,.Lnext
    movs r0,#12
    b .Lfail
.Lcopy:
    cbz r2,.Lnext
.Lblank:
    cmp r12,#0
    bne .Lverify
    cmp r0,#6
    beq .Lissue
    b .Lnext
.Lverify:
    movs r0,#8
    b .Lfail
.Lpage:
    movs r0,#6
    str r0,[r4,#4]
.Lcheck:
    cbz r2,.Lnext
    movs r0,#9
    b .Lfail
.Lnext:
    adds r5,#1
    cmp r5,#16
    it eq
    moveq r5,#0
    str r5,[r4,#8]
    bne .Lreturn
    ldr r0,[r4,#4]
    cmp r0,#2
    bne .Lnot_scan
    ldr r0,[r4,#20]
    cmp r0,#0
    ite ne
    movne r0,#3
    moveq r0,#9
    b .Lset
.Lnot_scan:
    cmp r0,#6
    ite eq
    moveq r0,#9
    addne r0,#1
    b .Lset

.Lissue:
    bl .Lstatus
    cmp r0,#0
    bne .Lprotection
    movw r3,#0xd83d
    blx r3
    bl .Lstatus
    cmp r0,#2
    beq .Lwrite
    ands r0,#3
    cmp r0,#2
    bne .Lenable
    bl .Ldisable
.Lenable:
    movs r0,#7
    b .Lfail
.Lwrite:
    bl .Lselect
    ldr r0,[r4,#4]
    cmp r0,#3
    itte eq
    moveq r5,#0
    moveq r0,#0x20
    movne r0,#2
    blx r9
    lsrs r0,r7,#16
    blx r9
    ubfx r0,r7,#8,#8
    orrs r0,r5
    blx r9
    movs r0,#0
    blx r9
    ldr r0,[r4,#4]
    cmp r0,#3
    beq .Lfinish
    movs r5,#0
.Lput:
    ldrb r0,[r6,r5]
    blx r9
    adds r5,#1
    cmp r5,#256
    blo .Lput
.Lfinish:
    bl .Ldeselect
    str r8,[r4,#16]
    ldr r0,[r4,#4]
    adds r0,#1
    b .Lset

.Ldisable:
    push {r3,lr}
    bl .Lselect
    movs r0,#4
    blx r9
    pop {r3,lr}
.Ldeselect:
    movw r3,#0xd38d
    bx r3
.Lselect:
    movw r3,#0xd34d
    bx r3
.Lstatus:
    push {r3,lr}
    movw r3,#0xd88d
    blx r3
    uxtb r0,r0
    pop {r3,pc}
.Lexpected:
    ldr r2,=PROVISION_CHECKS
    ldr r3,[r4,#24]
    add.w r2,r2,r3,lsl #3
    ldr r2,[r2,r1,lsl #2]
    mvns r2,r2
    cmp r0,r2
    bx lr
.Lcrc:
    push {r4,r5}
    ldr r4,=0xedb88320
.Lbyte:
    ldrb r3,[r1],#1
    eors r0,r3
    movs r5,#8
.Lbit:
    lsrs r0,#1
    it cs
    eorcs r0,r4
    subs r5,#1
    bne .Lbit
    subs r2,#1
    bne .Lbyte
    pop {r4,r5}
    bx lr
.ltorg
