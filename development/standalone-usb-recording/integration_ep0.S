/* Standalone USB control and capture completion. */
.syntax unified
.cpu cortex-m4
.thumb
.text

.equ BOOT_PINS,        0x20002b28
.equ USB_SETUP,        0x20002698
.equ USB_CONFIGURED,   0x20004338
.equ RECORD_ALTERNATE, 0x20004348
.equ STALL_EP0,        0x8bd7
.equ STOCK_DISPATCH,   0xae41
.equ RESUME_DESC,      0xabd9
.equ RESUME_ALT,       0xaaeb
.equ STOCK_AUDIO_READY, 0xbddd
.equ CAPTURE_PRIMED,   0xcf5f
.equ USB_START_RETURN, 0xca09

.thumb_func
route_setup:
    ldr     r0, .Lboot_pins
    ldrb    r0, [r0]
    lsls    r0, r0, #28       /* The host can enumerate before UI mode is initialized. */
    bmi     .Lstock
    ldr     r0, .Lsetup_address
    ldrb    r1, [r0]
    tst     r1, #0x60
#ifdef OBSERVE_RETURN
    bne     .Lreturn_status
#else
    bne     .Lstock
#endif
    ldrb    r2, [r0, #1]
    cmp     r2, #10
    beq     .Linterface
    cmp     r2, #11
    bne     .Lstock
.Linterface:
    ldr     r3, =USB_CONFIGURED
    ldrb    r3, [r3]
    cmp     r3, #1
    bne     .Lstall
    ldrh    r3, [r0, #4]
    cmp     r3, #1
    bhi     .Lstall
    cmp     r2, #10
    beq     .Lget
    cmp     r1, #1
    bne     .Lstall
    ldrh    r1, [r0, #6]
    cbnz    r1, .Lstall
    ldrh    r1, [r0, #2]
    cmp     r1, r3             /* AC 0 accepts 0; capture 1 accepts 0 or 1. */
    bhi     .Lstall
    cbz     r3, .Lstock
#ifdef CAPTURE_48KHZ
#ifdef MASTER_USB_OPEN
    b.w     .Lsupervised_alternate
#else
    movs    r3, #2
    strh    r3, [r0, #4]       /* Use stock capture interface 2. */
    lsls    r1, r1, #1         /* External alts 0/1 become stock alts 0/2. */
    strh    r1, [r0, #2]
#endif
#else
    movs    r1, #2            /* Translate capture 1 to the stock capture path 2. */
    strh    r1, [r0, #4]
#endif
.Lstock:
#ifdef CAPTURE_48KHZ
    b.w     route_setup + ((STOCK_DISPATCH - 1) - USB_CODE_ADDRESS)
#else
    ldr     pc, =STOCK_DISPATCH
#endif
.Lget:
    cmp     r1, #0x81
    bne     .Lstall
    ldrh    r1, [r0, #2]
    cbnz    r1, .Lstall
    ldrh    r1, [r0, #6]
    cmp     r1, #1
    beq     .Lstock
.Lstall:
#ifdef CAPTURE_48KHZ
    b.w     route_setup + ((STALL_EP0 - 1) - USB_CODE_ADDRESS)
#else
    ldr     pc, =STALL_EP0
#endif
#ifdef OBSERVE_RETURN
.Lreturn_status:
    ldr     r2, [r0]          /* Exact vendor, device, IN request A2; wValue = 0. */
    movw    r3, #0xa2c0
    cmp     r2, r3
    bne     .Lstock
    ldr     r2, [r0, #4]      /* wIndex = 0, wLength = 1. */
    cmp     r2, #0x10000
    bne     .Lstall
    b.w     route_setup + (RETURN_STATUS_REPLY - USB_CODE_ADDRESS)
#endif
.balign 4
.Lsetup_address:
    .word   USB_SETUP
.ltorg

#ifdef OBSERVE_RETURN
.org 0x7c
#else
.org 0x68
#endif
.thumb_func
capture_dma_ready:
    ldr     r0, .Lboot_pins
    ldrb    r0, [r0]
    lsls    r0, r0, #28
    bmi     .Lcontroller_completion
#ifdef OBSERVE_RETURN
    b.w     route_setup + ((CAPTURE_PRIMED - 1) - USB_CODE_ADDRESS)
.Lcontroller_completion:
    b.w     route_setup + ((STOCK_AUDIO_READY - 1) - USB_CODE_ADDRESS)
#else
    ldr     pc, =CAPTURE_PRIMED     /* Advance the Standalone read index once its queue is primed. */
.Lcontroller_completion:
    ldr     pc, =STOCK_AUDIO_READY
#endif
.ltorg

#ifdef OBSERVE_RETURN
.org 0x8c
#else
.org 0x80
#endif
.thumb_func
select_configuration:
    ldr     r2, .Lboot_pins
    ldrb    r2, [r2]
    tst     r2, #8
    ite     eq
    ldreq   r1, =CAPTURE_PROFILE_ADDRESS
    ldrne   r1, [r3, r1]
    ldrh    r2, [r1, #2]
#ifdef OBSERVE_RETURN
    b.w     route_setup + ((RESUME_DESC - 1) - USB_CODE_ADDRESS)
#else
    ldr     pc, =RESUME_DESC
#endif
.ltorg

#ifdef OBSERVE_RETURN
.org 0xa2
#else
.org 0x9c
#endif
.thumb_func
reply_alternate:
    ldr     r3, .Lboot_pins
    ldrb    r3, [r3]
    lsls    r3, r3, #28
    bmi     .Lfinish_reply
#ifdef OBSERVE_RETURN
    ldrh.w  r3, [r2, #0x7c]  /* Stock GET_INTERFACE's USB state points to setup +0x78. */
#else
    ldr     r3, =USB_SETUP
    ldrh    r3, [r3, #4]
#endif
    cmp     r3, #1
    bne     .Lfinish_reply
    ldr     r3, =RECORD_ALTERNATE
    ldrb    r3, [r3]
#ifdef CAPTURE_48KHZ
    lsrs    r3, r3, #1         /* Report the external alternate, not the factory alternate. */
#endif
    strb    r3, [r1]
.Lfinish_reply:
    mov     r3, r2
    str     r1, [r3, #0x4c]
#ifdef OBSERVE_RETURN
    b.w     route_setup + ((RESUME_ALT - 1) - USB_CODE_ADDRESS)
#else
    ldr     pc, =RESUME_ALT
#endif
.ltorg

.org 0xc8
#ifdef MASTER_USB_OPEN
.Lsupervised_alternate:
    movs    r3, #2
    strh    r3, [r0, #4]
    lsls    r1, r1, #1
    strh    r1, [r0, #2]
    cbz     r1, .Lresume_dispatch
    ldr     r3, =MASTER_USB_OPEN
    ldr     r2, [r3]
    adds    r2, #1
    str     r2, [r3]
.Lresume_dispatch:
    b.w     route_setup + ((STOCK_DISPATCH - 1) - USB_CODE_ADDRESS)
.ltorg
#else
.thumb_func
usb_startup_mode:
    movw    r0, #USB_START_RETURN
#ifdef OBSERVE_RETURN
    cmp     r0, lr
    beq     .Lenable_usb
#else
    eor.w   r0, r0, lr
    cbz     r0, .Lenable_usb       /* Only the USB startup caller treats both positions alike. */
#endif
    ldr     r0, .Lboot_pins
    ldr     r0, [r0]
    ubfx    r0, r0, #3, #1
    bx      lr
.Lenable_usb:
#ifdef OBSERVE_RETURN
    movs    r0, #1
#else
    mov.w   r0, #1
#endif
    bx      lr
#endif
.balign 4
.Lboot_pins:
    .word   BOOT_PINS
