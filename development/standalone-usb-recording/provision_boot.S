/* The conventional A+B storage boot owns both USB and SSI3. Copy the
   fixed slices of the app into scratch before enabling the USB IRQ. */
.syntax unified
.cpu cortex-m4
.thumb
.text
    b.w .Lsetup
    b.w .Linit
    b.w .Lpoll

.Lsetup:
    ldr     r3, =0x20002400
    ldrb    r3, [r3]
    cmp     r3, #0x53
    bne     .Lnormal
    ldr     pc, =PROVISION_EP0
.Lnormal:
    ldr     pc, =DUAL_SETUP
.Linit:
    ldr     r4, =PROVISION_STATE
    movs    r0, #0
    movs    r1, #11
.Lclear:
    stmia   r4!, {r0}
    subs    r1, #1
    bne     .Lclear
    ldr     r6, =PROVISION_DIRECTORY
    ldr     r7, =0xd8a9
.Lcopy:
    ldrh    r1, [r6]
    cbz     r1, .Lonline
    ldrh    r0, [r6, #2]
    ldrh    r2, [r6, #4]
    add.w   r0, r0, #0x20000000
    adds    r6, #6
    blx     r7
    b       .Lcopy
.Lonline:
#ifdef SERVICE_SCREEN
    /* The original timer is already scanning the front panel. Prepare
       all five brightness rows before switching its display pointer. */
    ldr     r0, =0x20002a04
    ldr     r1, =0x3e757c00       /* U, factory 5 as S, b. */
    mov     r3, r0
    movs    r2, #5
.Lglyph:
    str     r1, [r3], #8
    subs    r2, #1
    bne     .Lglyph
    dmb
    str     r0, [r0, #-4]
#endif
    dsb
    isb
    ldr     r3, =0x9319
    blx     r3
    b       .Lresume
.Lpoll:
    ldr     r4, =PROVISION_STATE+40
    ldr     r0, [r4]
    adds    r1, r0, #1
    str     r1, [r4]
    ldr     r3, =PROVISION_WORKER
    blx     r3
    movw    r0, #1000
    ldr     r3, =0xd29d
    blx     r3
.Lresume:
    ldr     pc, =DUAL_STORAGE
.ltorg
