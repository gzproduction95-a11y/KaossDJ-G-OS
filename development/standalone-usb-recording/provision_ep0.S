/* Fixed-sector installation transport. The setup packet supplies only
   a sector index, a direction or four data bytes. No address or code
   pointer comes from USB. The foreground worker owns NOR writes. */
.syntax unified
.cpu cortex-m4
.thumb
.text
#ifndef PROVISION_LAST
#define PROVISION_LAST 5
#define PROVISION_MAGIC 0x3750444b /* KDP7 */
#endif
.thumb_func
provision_setup:
    ldr     r0, =0x20002400
    ldrb    r0, [r0]
    cmp     r0, #0x53
    bne     .Lnext
    ldr     r0, =0x20002698
    ldrb    r1, [r0, #1]
    subs    r1, #0xe8
    cmp     r1, #3
    bhi     .Lother
    ldr     r2, =0x20004338
    ldrb    r2, [r2]
    cmp     r2, #1
    bne     .Lstall
    ldr     r2, =0x20002b28
    ldrb    r2, [r2]
    tst     r2, #8
    bne     .Lstall
    ldr     r3, =PROVISION_STATE
    cmp     r1, #3
    beq     .Lstatus
    ldrb    r2, [r0]
    cmp     r2, #0x40
    bne     .Lstall
    ldrh    r2, [r0, #6]
    cmp     r2, #0
    bne     .Lstall
    ldr     r2, [r3]
    cmp     r2, #0
    bne     .Lstall             /* Worker has not yet taken the request. */
    ldr     r2, [r3, #4]
    cbz     r2, .Lidle
    cmp     r2, #10
    blo     .Lstall
    cmp     r1, #0
    bne     .Lstall
.Lidle:
    cbz     r1, .Lbegin
    ldr     r2, [r3, #36]       /* 0 = unarmed, 1..1025 = staged words + 1. */
    cmp     r2, #0
    beq     .Lstall
    cmp     r1, #1
    beq     .Lword
    movw    r12, #1025
    cmp     r2, r12
    bne     .Lstall
    ldrh    r1, [r0, #2]
    ldrh    r2, [r0, #4]
    orrs    r1, r2
    bne     .Lstall
    dmb
    movs    r1, #1
    str     r1, [r3]
    b       .Lack
.Lbegin:
    ldrh    r1, [r0, #2]
    cmp     r1, #PROVISION_LAST
    bhi     .Lstall
    ldrh    r2, [r0, #4]
    cmp     r2, #1
    bhi     .Lstall
    str     r1, [r3, #24]
    str     r2, [r3, #32]
    movs    r0, #0
    str     r0, [r3, #8]
    str     r0, [r3, #12]
    movs    r1, #1
    str     r1, [r3, #36]
    str     r0, [r3, #4]
    b       .Lack
.Lword:
    movw    r12, #1025
    cmp     r2, r12
    bhs     .Lstall
    ldrh    r1, [r0, #2]
    ldrh    r0, [r0, #4]
    orr     r1, r1, r0, lsl #16
    ldr     r0, =PROVISION_BUFFER-4
    str     r1, [r0, r2, lsl #2]
    adds    r2, #1
    str     r2, [r3, #36]
.Lack:
    ldr     r0, =0x40050000
    movs    r1, #0
    movs    r2, #1
    ldr     pc, =0xe291
.Lstatus:
    ldrb    r1, [r0]
    cmp     r1, #0xc0
    bne     .Lstall
    ldrh    r1, [r0, #2]
    ldrh    r2, [r0, #4]
    orrs    r1, r2
    bne     .Lstall
    ldrh    r2, [r0, #6]
    cmp     r2, #24
    bne     .Lstall
    ldr     r1, =PROVISION_REPLY
    ldr     r0, =PROVISION_MAGIC
    str     r0, [r1]
    ldr     r0, [r3]
    ldr     r12, [r3, #4]
    orr     r0, r0, r12
    str     r0, [r1, #4]
    ldr     r0, [r3, #36]
    cbz     r0, .Lcount
    subs    r0, #1
.Lcount:
    str     r0, [r1, #8]
    ldr     r0, [r3, #12]
    str     r0, [r1, #12]
    ldr     r0, [r3, #24]
    str     r0, [r1, #16]
    ldr     r0, [r3, #32]
    str     r0, [r1, #20]
    ldr     r3, =0x20002620
    str     r1, [r3, #0x4c]
    str     r2, [r3, #0x50]
    movs    r0, #0
    ldr     pc, =0x8a39
.Lother:
    /* While a NOR operation is pending or active, even a storage read
       or a live-mode transition could collide with the SPI owner. */
    ldrb    r1, [r0]
    tst     r1, #0x40
    beq     .Lnext
    ldr     r3, =PROVISION_STATE
    ldr     r1, [r3]
    cbnz    r1, .Lstall
    ldr     r1, [r3, #4]
    cbz     r1, .Lnext
    cmp     r1, #10
    blo     .Lstall
    /* After a NOR timeout a later fresh boot must recheck BUSY before
       array reads. Do not enter live mode or issue read commands here. */
    bhi     .Lstall
.Lnext:
    ldr     pc, =PROVISION_NEXT
.Lstall:
    ldr     pc, =0x8bd7
.ltorg
