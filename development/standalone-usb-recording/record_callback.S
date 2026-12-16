/* Emulator callback for stock 1.06, independent of flash placement and USB setup. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.balign 4

.equ AUDIO_STATE,         0x20001c00
.equ BOOT_PINS,           0x20002b28
.equ PCM_OUTPUT,          0x20001d8c
.equ BOARD_READY,         0x20000400
#ifdef FIXED_CAPTURE_LEVEL
.equ UI_MODE,             0x20000e70
#else
.equ LAB_CAPTURE_GAIN,    0x20006450 /* Emulator only: 0 disables, otherwise Q13 + 1. */
#endif
.equ FACTORY_LOCAL,      0x8101
.equ FACTORY_ENQUEUE,    0x7d4f
.equ FACTORY_ENQUEUE_INPUT, 0x7da1
.equ FACTORY_CAPTURE,    0x7ffd

#if defined(CAPTURE_BEFORE_GAIN) && !defined(FIXED_CAPTURE_LEVEL)
#error "Pre-gain capture uses the factory input callback with no capture gain override."
#endif

.global standalone_record_callback
.thumb_func
standalone_record_callback:
.Lcallback_base:
#ifdef MASTER_GAIN_GATE
    nop                         /* The acknowledged callback starts two bytes later. */
#else
    push    {r4, lr}
#endif
#ifndef CAPTURE_BEFORE_GAIN
    ldr     r0, =FACTORY_LOCAL
    blx     r0
#endif

#ifdef FIXED_CAPTURE_LEVEL
    ldr     r0, =UI_MODE
    ldrb    r0, [r0]
    cbz     r0, .Lstandalone
#ifdef CAPTURE_BEFORE_GAIN
#ifdef MASTER_GAIN_GATE
                                /* Both callback addresses defer to stock in Controller. */
    b.w     .Lcallback_base + ((FACTORY_LOCAL - 1) - CALLBACK_ADDRESS)
#else
    b       .Lreturn_local
#endif
#else
    pop     {r4, pc}
#endif
.Lstandalone:
#ifdef MASTER_GAIN_GATE
    push    {r4, lr}
#endif
#endif
    ldr     r4, =AUDIO_STATE
    ldr     r0, =BOARD_READY
    ldrb    r0, [r0]
    cbz     r0, .Lidle
    ldrb    r0, [r4, #9]        /* Stock SET_INTERFACE record-active flag. */
    cbz     r0, .Lidle
    ldrb    r0, [r4, #10]       /* Stock PCM service reinitialization flag. */
    cbz     r0, .Lrecord
    movs    r0, #0
    strb    r0, [r4, #10]
    bl      .Lclear_capture

.Lrecord:
#ifdef CAPTURE_BEFORE_GAIN
#ifdef MASTER_RESIDENT_ENQUEUE
    ldr     r0, =MASTER_RESIDENT_ENQUEUE
    blx     r0
#elif defined(OBSERVE_RETURN) || defined(MASTER_GAIN_GATE)
    bl      .Lcallback_base + ((FACTORY_ENQUEUE_INPUT - 1) - CALLBACK_ADDRESS)
#else
    ldr     r0, =FACTORY_ENQUEUE_INPUT
    blx     r0                 /* Take the same pre-gain PCM as stock Controller. */
#endif
    bl      .Llocal            /* Apply normal local gain before building USB packets. */
#else
    ldr     r1, =PCM_OUTPUT     /* Four slots per frame, after stock MCU gain. */
#ifndef FIXED_CAPTURE_LEVEL
    ldr     r0, =LAB_CAPTURE_GAIN
    ldrh    r0, [r0]
    subs    r0, r0, #1
    cmp.w   r0, #8192
    bhs     .Loriginal_level    /* Disabled, unity or invalid calibration. */
    sub     sp, #64
    mov     r2, sp
    bl      .Lscale_stereo_copy
    mov     r1, sp
    bl      .Lenqueue
    add     sp, #64
    b       .Lencode

.Loriginal_level:
#endif
    bl      .Lenqueue
#endif
.Lencode:
    bl      .Lcapture_service
    pop     {r4, pc}

#ifndef CAPTURE_BEFORE_GAIN
.Lenqueue:
    add.w   r0, r4, #0x30
    movs    r2, #4
    ldr     r3, =FACTORY_ENQUEUE
    bx      r3
#endif

#ifndef FIXED_CAPTURE_LEVEL
.Lscale_stereo_copy:
    /* Q13 gain on a private copy. The stock encoder uses only slots 0 and 1. */
    push    {r4, r5, r6, lr}
    mov     r4, r2
    movs    r5, #4
.Lnext_frame:
    movs    r6, #2
.Lnext_channel:
    ldr     r2, [r1], #4
    smull   r2, r3, r2, r0
    lsrs    r2, r2, #13
    orr.w   r2, r2, r3, lsl #19
    str     r2, [r4], #4
    subs    r6, r6, #1
    bne     .Lnext_channel
    ldmia   r1!, {r2, r3}
    stmia   r4!, {r2, r3}
    subs    r5, r5, #1
    bne     .Lnext_frame
    pop     {r4, r5, r6, pc}
#endif

.Lidle:
    bl      .Lclear_capture
#ifdef CAPTURE_BEFORE_GAIN
.Lreturn_local:
    bl      .Llocal
#endif
    pop     {r4, pc}

#ifdef CAPTURE_BEFORE_GAIN
.Llocal:
#ifdef MASTER_RESIDENT_LOCAL
    ldr     pc, =MASTER_RESIDENT_LOCAL
#elif defined(MASTER_GAIN_GATE)
    b.w     .Lcallback_base + (MASTER_GAIN_GATE - CALLBACK_ADDRESS)
#elif defined(OBSERVE_RETURN)
    b.w     .Lcallback_base + ((FACTORY_LOCAL - 1) - CALLBACK_ADDRESS)
#else
    ldr     r0, =FACTORY_LOCAL
    bx      r0
#endif
#endif

.Lclear_capture:
    movs    r0, #0
    strb    r0, [r4, #5]        /* No partial packet in progress. */
    strb    r0, [r4, #13]       /* Not yet primed for capture. */
    strh    r0, [r4, #0x30]     /* PCM ring write and read indices. */
    strb.w  r0, [r4, #0x32]     /* PCM ring occupancy. */
    bx      lr

.Lcapture_service:
    /* Match the frame used by the stock record branch and common return. */
    push.w  {r0-r8, lr}
    mov     r6, r4
#if defined(OBSERVE_RETURN) || defined(MASTER_GAIN_GATE)
    b.w     .Lcallback_base + ((FACTORY_CAPTURE - 1) - CALLBACK_ADDRESS)
#else
    ldr     r0, =FACTORY_CAPTURE
    bx      r0                  /* Skip the host playback branch entirely. */
#endif

#ifdef CAPTURE_SSI0_SELECTOR_OFFSET
    .org CAPTURE_SSI0_SELECTOR_OFFSET
    /* Called by the stereo encoder after it pops four samples onto its stack. */
    subs    r7, #3              /* Original packet output pointer adjustment. */
#ifdef MASTER_GAIN_GATE
    ldr     r1, [r6, #0x24]     /* Stock ISR's current callback pointer. */
    movw    r2, #(CALLBACK_ADDRESS + 1)
    cmp     r1, r2
    ite     eq
    addeq   r1, sp, #8          /* Original 48 kHz Standalone test records SSI0. */
    movne   r1, sp              /* Confirmed Master or stock Controller records SSI2. */
#else
    ldrb.w  r1, [r6, #(BOOT_PINS - AUDIO_STATE)]
    lsls    r1, r1, #28         /* Boot switch bit 3, also valid before UI initialization. */
    ite     pl
    addpl   r1, sp, #8          /* Standalone takes SSI0, slots 2/3. */
    movmi   r1, sp              /* Controller keeps SSI2, slots 0/1. */
#endif
    bx      lr
#endif

.ltorg

#ifdef OBSERVE_RETURN
.org 0x64
.thumb_func
return_status_reply:
    sub.w   r3, r0, #0x78        /* Recover EP0 state from the setup pointer. */
    ldr     r1, =0x20002ad5      /* One byte set after native B6 71 return. */
    push    {r3, lr}            /* Match the frame of stock GET_INTERFACE. */
    str     r1, [r3, #0x4c]
    movs    r0, #0
    b.w     .Lcallback_base + (0xaaea - CALLBACK_ADDRESS)
.ltorg
#endif
