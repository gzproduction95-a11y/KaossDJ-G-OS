/* Simulator-only EP0 controls for the fixed original-sector recovery worker.
 * Four aligned u32 fields: pending, phase, page, error. Only pending is
 * published here. The normal-mode task owns actual recovery and progress.
 * Callers supply the previous KDJ3 handler, simulation state, and reply RAM. */
.syntax unified
.cpu cortex-m4
.thumb
.text
#ifdef FIXED_RECORDING_INSTALL
.equ JOB_START, 0xda
#elif defined(RECOVERY_MASTER) && defined(RESIDENT_INSTALL)
.equ JOB_START, 0xe5
#elif defined(RECOVERY_MASTER)
.equ JOB_START, 0xe4
#elif defined(RESIDENT_INSTALL)
.equ JOB_START, 0xe3
#elif defined(RECOVERY_RESIDENT)
.equ JOB_START, 0xe2
#elif defined(RECOVERY_THREE)
.equ JOB_START, 0xde
#else
.equ JOB_START, 0xd8
#endif
.thumb_func
recovery_setup:
    ldr     r0, =0x20002698              /* USB setup packet */
    ldrb    r1, [r0, #1]
    cmp     r1, #0xa0
    beq     .Llegacy_spi
    cmp     r1, #0xa1
    beq     .Llegacy_spi
    cmp     r1, #0xd6
    beq     .Lcheck_vendor
    cmp     r1, #0xd7
    beq     .Lcheck_vendor
    cmp     r1, #JOB_START
    beq     .Lcheck_vendor
    cmp     r1, #0xd9
    bne     .Lprevious
.Lcheck_vendor:
    ldrb    r2, [r0]
    and     r3, r2, #0x60
    cmp     r3, #0x40
    bne     .Lprevious
    ldr     r3, =0x20002400              /* Exact opt-in marker from early Standalone A+B */
    ldrb    r3, [r3]
    cmp     r3, #0x53
    bne     .Lstall
    ldr     r3, =0x20002b28              /* Debounced boot switch */
    ldrb    r3, [r3]
    tst     r3, #8
    bne     .Lstall
    ldr     r3, =0x20000e70              /* Controller runtime mode, if initialized */
    ldrb    r3, [r3]
    cbnz    r3, .Lstall
    ldr     r3, =0x20004338
    ldrb    r3, [r3]
    cmp     r3, #1
    bne     .Lstall
    cmp     r1, #0xd6
    bne     .Lcontrol
    ldr     pc, =RECOVERY_PROBE
.Lcontrol:
    ldrh    r3, [r0, #2]
    cbnz    r3, .Lstall
    ldrh    r3, [r0, #4]
    cbnz    r3, .Lstall
    ldrh    r3, [r0, #6]
    cmp     r1, #JOB_START
    bne     .Lquery
    cmp     r2, #0x40                    /* OUT, device, no payload */
    bne     .Lstall
    cbnz    r3, .Lstall
    ldr     r0, =RECOVERY_STATE
    ldr     r1, [r0, #4]
    cbnz    r1, .Lack
    ldr     r1, [r0]
    cbnz    r1, .Lack
    movs    r1, #1
    str     r1, [r0]
    dmb
.Lack:
    ldr     r0, =0x40050000
    movs    r1, #0
    movs    r2, #1
    ldr     pc, =0xe291                  /* Stock EP0 setup ACK with DATAEND */
.Lquery:
    cmp     r2, #0xc0                    /* IN, device, exactly 16 bytes */
    bne     .Lstall
    cmp     r1, #0xd7
    bne     .Lprogress
#ifdef RECOVERY_MASTER
    cmp     r3, #36
#elif defined(RECOVERY_RESIDENT)
    cmp     r3, #32
#elif defined(RECOVERY_THREE)
    cmp     r3, #24
#else
    cmp     r3, #16
#endif
    bne     .Lstall
    mov     r2, r3
    adr     r1, .Lcapability
    b       .Lreply
.Lprogress:
#ifdef RECOVERY_THREE
    cmp     r3, #20
#else
    cmp     r3, #16
#endif
    bne     .Lstall
    ldr     r12, =RECOVERY_STATE
    ldmia   r12, {r0-r3}
    ldr     r12, =RECOVERY_SCRATCH
    stmia   r12, {r0-r3}
    mov     r1, r12
#ifdef RECOVERY_THREE
    ldr     r0, =RECOVERY_STATE
    ldr     r0, [r0,#24]
    str     r0, [r1,#16]
    movs    r2, #20
#else
    movs    r2, #16
#endif
.Lreply:
    ldr     r3, =0x20002620
    str     r1, [r3, #0x4c]
    str     r2, [r3, #0x50]
    movs    r0, #0
    ldr     pc, =0x8a39                  /* Stock EP0 IN */
.Lprevious:
    ldr     pc, =RECOVERY_NEXT
.Lstall:
    ldr     pc, =0x8bd7
.Llegacy_spi:
    ldrb    r2, [r0]
    cmp     r2, #0xc0                    /* Only KDJ3's device IN reads can select this flash */
    bne     .Lprevious
    ldr     r2, =0x20002400
    ldrb    r2, [r2]
    cmp     r2, #0x53
    bne     .Lprevious
    ldr     r2, =RECOVERY_STATE
    ldr     r3, [r2]
    cmp     r3, #0
    bne     .Lstall
    ldr     r3, [r2, #4]
    cmp     r3, #0                       /* Untouched boot, before START */
    beq     .Lprevious
    cmp     r3, #10                      /* Worker finished and final readback matched */
    beq     .Lprevious
    b       .Lstall                      /* Busy, failed, or unrecognized worker phase */
.balign 4
.Lcapability:
#ifdef FIXED_RECORDING_INSTALL
    .ascii  "KDI1"
#elif defined(RECOVERY_MASTER) && defined(RESIDENT_INSTALL)
    .ascii  "KDI6"
#elif defined(RECOVERY_MASTER)
    .ascii  "KDR6"
#elif defined(RESIDENT_INSTALL)
    .ascii  "KDI5"
#elif defined(RECOVERY_RESIDENT)
    .ascii  "KDR5"
#elif defined(RECOVERY_THREE)
    .ascii  "KDR3"
#else
    .ascii  "KDR1"
#endif
    .word   1, 0x70000, 4096
#ifdef RECOVERY_RESIDENT
    .word   0x1c000, 0x1f000, 0x55000, 0x6f000
#ifdef RECOVERY_MASTER
    .word   0x80000
#endif
#elif defined(RECOVERY_THREE)
    .word   0x74000, 0x7f000
#endif
.ltorg
