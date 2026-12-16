/* Both extensions have their original T4 fallback until the loader
   validates the panel image for this exact build. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
guard:
#ifdef PANEL_EVENT
    ldr r3, =PANEL_READY
    ldr r3, [r3]
    cmp r3, #1
    bne .Lstock
    ldr pc, =PANEL_EVENT
.Lstock:
    ldr pc, =T4_PANEL_EVENT
#else
    ldr r3, =0x20004a40
    ldr r3, [r3]
    cmp r3, #1
    bne .Lstock
    ldr r3, =PANEL_READY
    ldr r3, [r3]
    cmp r3, #1
    bne .Lstock
    ldr pc, =PANEL_PACKET
.Lstock:
    b.w guard + (0xc7a2 - GUARD)
#endif
.ltorg
