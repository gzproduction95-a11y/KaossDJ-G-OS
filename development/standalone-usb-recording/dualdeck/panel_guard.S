/* Only the normal RAM-validated Standalone scan consumes the two chords. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
panel_guard:
    ldr r2, =0x20004a40
    ldr r2, [r2]
    cmp r2, #1
    bne old
    ldr r2, =0x20000e70
    ldrb r2, [r2]
    cbnz r2, old
    ldr pc, =PANEL_ENTRY
old:
    b.w panel_guard + (0x7780 - GUARD)
.ltorg
