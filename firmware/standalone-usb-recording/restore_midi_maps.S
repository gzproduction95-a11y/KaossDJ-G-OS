/* Bounded expansion for the three immutable 643-byte Korg maps.
   r0: original destination; r1: compressed source. r0 is returned unchanged. */
.syntax unified
.cpu cortex-m4
.thumb
.text
#ifdef MAP_DELTA
.thumb_func
expand_selected_map:
    push    {r4-r7, lr}
    mov     r4, r0
    mov     r5, r1
    adr.w   r1, .Lmap_data
    cmp     r1, r5
    beq     .Lbase_only
    sub     sp, #644                 /* 643 bytes plus ABI alignment */
    bl      expand_midi_map
    mov     r0, sp
    mov     r1, r5
    bl      expand_midi_map
    mov     r1, r0
    mov     r0, r4
    movw    r2, #643
.Lxor:
    ldrb    r3, [r4]
    ldrb    r5, [r1], #1
    eors    r3, r5
    strb    r3, [r4], #1
    subs    r2, #1
    bne     .Lxor
    add     sp, #644
    pop     {r4-r7, pc}
.Lbase_only:
    pop.w   {r4-r7, lr}
#endif
.thumb_func
expand_midi_map:
    push    {r4-r7, lr}
    mov     r3, r0
    movw    r2, #643
.Ltoken:
    ldrb    r4, [r1], #1
    cmp     r4, #128
    blo     .Lliteral
    cmp     r4, #255
    beq     .Lescaped
    cmp     r4, #192
    bhs     .Llong
    ubfx    r5, r4, #4, #2
    and     r4, #15
    b       .Lbackref
.Llong:
    ubfx    r5, r4, #2, #4
    ldrb    r6, [r1], #1
    and     r4, #3
    orr     r4, r6, r4, lsl #8
.Lbackref:
    adds    r5, #3
    mvns    r4, r4                    /* predecessor distance minus one */
    add     r4, r3
    subs    r2, r2, r5
.Lcopy:
    ldrb    r6, [r4], #1
    strb    r6, [r3], #1
    subs    r5, #1
    bne     .Lcopy
    b       .Lmore
.Lescaped:
    ldrb    r4, [r1], #1
    cmp     r4, #128
    blo     .Lrows
.Lliteral:
    strb    r4, [r3], #1
    subs    r2, #1
.Lmore:
    cmp     r2, #0
    bne     .Ltoken
    pop     {r4-r7, pc}
.Lrows:
    lsrs    r5, r4, #5
    adds    r5, #3
    ands.w  r7, r4, #31
    subs    r4, r3, r5
.Lrow:
    ldrb    r6, [r4], #1
    adds    r6, #1
    strb    r6, [r3], #1
    subs    r6, r5, #1
    mov     r12, r6
.Lrow_copy:
    ldrb    r6, [r4], #1
    strb    r6, [r3], #1
    subs.w  r12, r12, #1
    bne     .Lrow_copy
    subs    r2, r2, r5
    subs    r7, #1
    bpl     .Lrow
    b       .Lmore
#ifdef MAP_DELTA
    .balign 4
.Lmap_data:
#endif
