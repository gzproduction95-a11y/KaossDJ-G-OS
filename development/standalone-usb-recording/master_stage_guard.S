/* Remain in factory local and UART processing if the cold loader rejected
   its payload. Standalone USB then offers silence until Master is available. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
stage_uart:
    ldr     r3, =MASTER_STAGE_READY
    ldr     r3, [r3]
    cmp     r3, #1
    bne     .Lstock_uart
    ldr     pc, =(STAGE_UART_CODE | 1)
.Lstock_uart:
    ldr     pc, =0xb6b9
.ltorg

.org 0x40
.thumb_func
stage_local:
    ldr     r0, =MASTER_STAGE_READY
    ldr     r0, [r0]
    cmp     r0, #1
    bne     .Lstock_local
    ldr     pc, =(STAGE_LOCAL_CODE | 1)
.Lstock_local:
    ldr     pc, =0x8101
.ltorg

.org 0x80
.thumb_func
stage_enqueue:
    ldr     r0, =MASTER_STAGE_READY
    ldr     r0, [r0]
    cmp     r0, #1
    bne     .Lno_master
    ldr     pc, =(STAGE_ENQUEUE_CODE | 1)
.Lno_master:
    addw    r0, r4, #0x30
    adr     r1, .Lzero_pcm
    movs    r2, #4
    ldr     pc, =0x7d4f
.ltorg
.balign 4
.Lzero_pcm:
    .space 64, 0
