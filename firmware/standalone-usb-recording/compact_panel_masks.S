/* R1 is the stock 0..24 index. Rows 1–24 repeat in groups of three.
   R0 returns the byte offset in the eight-byte-pair representation. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
panel_mask_offset:
    adds    r0, r1, #2
    movs    r1, #3
    udiv    r0, r0, r1
    lsls    r0, r0, #3
    bx      lr
