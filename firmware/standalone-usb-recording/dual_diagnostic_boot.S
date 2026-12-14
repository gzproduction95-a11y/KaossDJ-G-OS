/* Offline KDJ6/live boot bridge. Only a pending, one-shot live selection
   can cause the early loader to run. Stock IPL and service keys are
   already handled before this hook. No storage writes. */
.syntax unified
.cpu cortex-m4
.thumb
.text
    b.w .Lkeys
    b.w .Lusb_start
    b.w .Lprofile
    b.w .Lsetup
    b.w .Luart
    b.w .Lpoll
    b.w .Lstorage
    b.w .Lc_init

.Lc_init:
    /* Run before the original application initializes SRAM, including
       before any original higher-priority IPL or service key can branch. */
    ldr     r1, =LIVE_STATE
    movs    r2, #0
    str     r2, [r1, #8]
    str     r2, [r1, #12]
    str     r2, [r1, #16]
    ldr     pc, =0xd945

.Lkeys:
    ldr     r1, =LIVE_STATE
    ldr     r2, [r1]
    ldr     r3, [r1, #4]
    mov.w   r12, #0
    str     r12, [r1]
    str     r12, [r1, #4]
    str     r12, [r1, #8]
    mvns    r2, r2
    cmp     r2, r3
    bne     .Lstock_keys
    ldr     r1, =LIVE_SELECT
    cmp     r1, r3
    bne     .Lstock_keys
    ldr     r1, =0x400fe05c      /* TM4C1233D5PZ RESC.WDT0. */
    ldr     r1, [r1]
    and     r1, r1, #0x18       /* A simultaneous SW cause belongs to IPL. */
    cmp     r1, #8
    bne     .Lstock_keys
    ldr     r1, =0x20002b28
    ldrb    r1, [r1]
    tst     r1, #8
    bne     .Lstock_keys
    /* Preserve the arguments to the factory key fallback. On this path
       PB3 is still low from the native write at C9AC. */
    push    {r0, lr}
    ldr     r3, =0xd2c5
    blx     r3
    ldr     r3, =LIVE_LOADER
    blx     r3
    cmp     r0, #1
    pop.w   {r0, lr}
    bne     .Lstock_keys
    ldr     r1, =LIVE_CONTEXT
    movs    r2, #0
    str     r2, [r1]             /* No in-flight snapshot can survive. */
    ldr     r1, =LIVE_READY
    movs    r2, #1
    str     r2, [r1]
    /* Continue normal Standalone startup even if the user still holds A+B. */
    movs    r0, #0
    ldr     pc, =0x944d
.Lstock_keys:
    ldr     pc, =KDJ6_KEYS

.Lusb_start:
    ldr     r0, =0x20002b28
    ldr     r0, [r0]
    ubfx    r0, r0, #3, #1
    cbnz    r0, .Lmode_return
    movw    r3, #0xca09
    cmp     lr, r3
    bne     .Lmode_return
    ldr     r3, =LIVE_READY
    ldr     r0, [r3]
.Lmode_return:
    bx      lr

.Lprofile:
    ldr     r2, =LIVE_READY
    ldr     r2, [r2]
    cmp     r2, #1
    bne     .Lold_config
    ldr     r1, =KDJ6_PROFILE
    ldrh    r2, [r1, #2]
    ldr     pc, =0xabd9
.Lold_config:
    ldr     pc, =KDJ6_CONFIG

.Lsetup:
    ldr     r3, =LIVE_READY
    ldr     r3, [r3]
    cmp     r3, #1
    bne     .Lold_setup
    ldr     r0, =0x20002698
    ldrb    r1, [r0, #1]
    cmp     r1, #0xd9
    beq     .Lcapability
    ldr     pc, =LIVE_SETUP
.Lold_setup:
    ldr     r0, =0x20002698
    ldrb    r1, [r0, #1]
    cmp     r1, #0xd8
    beq     .Lselect
    ldr     pc, =KDJ6_SETUP
.Lcapability:
    ldrh    r1, [r0]
    movw    r2, #0xd9c0
    cmp     r1, r2
    bne     .Lstall
    ldrh    r1, [r0, #6]
    cmp     r1, #8
    bne     .Lstall
    b       .Lcheck_fields
.Lselect:
    ldr     r1, =0x20002400
    ldrb    r1, [r1]
    cmp     r1, #0x53
    bne     .Lstall
    ldrh    r1, [r0]
    movw    r2, #0xd840
    cmp     r1, r2
    bne     .Lstall
    ldrh    r1, [r0, #6]
    cbnz    r1, .Lstall
.Lcheck_fields:
    ldrh    r1, [r0, #2]
    ldrh    r2, [r0, #4]
    orrs    r1, r2
    bne     .Lstall
    ldr     r1, =0x20004338
    ldrb    r1, [r1]
    cmp     r1, #1
    bne     .Lstall
    ldr     r1, =0x20002b28
    ldrb    r1, [r1]
    tst     r1, #8
    bne     .Lstall
    ldrb    r1, [r0, #1]
    cmp     r1, #0xd8
    bne     .Lreply_live
    ldr     r0, =LIVE_STATE
    movs    r1, #1
    str     r1, [r0, #12]        /* The parked foreground owns SPI and reset. */
    dmb
    ldr     r0, =0x40050000
    movs    r1, #0
    movs    r2, #1
    ldr     pc, =0xe291
.Lreply_live:
    ldr     r0, =0x20002620
    adr     r1, .Llive_profile
    movs    r2, #8
    str     r1, [r0, #0x4c]
    str     r2, [r0, #0x50]
    movs    r0, #0
    ldr     pc, =0x8a39
.Lstall:
    ldr     pc, =0x8bd7

.Luart:
    ldr     r3, =LIVE_READY
    ldr     r3, [r3]
    cmp     r3, #1
    bne     .Lold_uart
    ldr     pc, =LIVE_UART
.Lold_uart:
    ldr     pc, =0xb6b9

.Lpoll:
    ldr     r3, =LIVE_READY
    ldr     r3, [r3]
    cmp     r3, #1
    bne     .Lold_poll
    ldr     pc, =LIVE_POLL
.Lold_poll:
    ldr     pc, =0xb97f

.Lstorage:
    ldr     r5, =LIVE_STATE
    ldr     r0, [r5, #12]
    cmp     r0, #1
    beq     .Lactivate
#ifdef PROVISION_POLL
    ldr     pc, =PROVISION_POLL
#else
    wfi
    b       .Lstorage
#endif
.Lactivate:
    /* No array read can race the loader. This routine runs in the same
       foreground as boot, after the EP0 status handler has returned. */
    movs    r0, #0
    str     r0, [r5, #12]
    cpsid   i
    ldr     r3, =LIVE_LOADER
    blx     r3
    cpsie   i
    cmp     r0, #1
    bne     .Lstorage
    movw    r0, #10000
    ldr     r3, =0xd29d
    blx     r3
    cpsid   i
    /* The stock IPL treats RESC.SW as a request to enter its USB writer.
       The watchdog reset goes through normal application validation. */
    ldr     r3, =0x400fe000
    ldr.w   r2, [r3, #0x600]
    orr     r1, r2, #1
    str.w   r1, [r3, #0x600]
    movw    r0, #4096
.Lwatchdog_wait:
    ldr.w   r1, [r3, #0xa00]
    lsls    r1, #31
    bmi     .Lwatchdog_ready
    subs    r0, #1
    bne     .Lwatchdog_wait
    b       .Lwatchdog_refused
.Lwatchdog_ready:
    ldr     r1, =0x40000000
    ldr     r0, [r1, #8]
    tst     r0, #7
    bne     .Lwatchdog_refused
    ldr     r0, =0x1acce551
    str.w   r0, [r1, #0xc00]
    movs    r0, #1
    str     r0, [r1, #12]
    mov.w   r0, #0x10000
    str     r0, [r1]
    movs    r0, #2              /* RESEN before INTEN locks WDTCTL. */
    str     r0, [r1, #8]
    ldr     r2, [r3, #0x5c]
    bic     r2, r2, #0x18
    str     r2, [r3, #0x5c]
    ldr     r0, =LIVE_SELECT
    mvns    r2, r0
    str     r2, [r5]
    str     r0, [r5, #4]
    dsb
    movs    r0, #3              /* RESEN + INTEN. IRQs remain masked. */
    str     r0, [r1, #8]
.Lhalt:
    b       .Lhalt
.Lwatchdog_refused:
    str.w   r2, [r3, #0x600]   /* Restore the original clock gating. */
    cpsie   i
    b       .Lstorage
.balign 4
.Llive_profile:
    .ascii "KDL1"
    .word 1
.ltorg
