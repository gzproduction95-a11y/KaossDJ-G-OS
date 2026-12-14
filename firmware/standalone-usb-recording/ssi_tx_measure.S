/* Offline measurement writer. R0 points to four factory output frames of
   A-L/A-R/B-L/B-R. R1 points to the 16 requested nibbles, or null when
   outside the mutually agreed measurement window. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.balign 4
.thumb_func
ssi_tx_measure:
    cbz r1, done
    push {r4}
    movs r2, #16
again:
    ldr r3, [r0]
    ldrb r4, [r1], #1
    and r4, r4, #15
    bic r3, r3, #0xf0
    orr r3, r3, r4, lsl #4
    str r3, [r0], #4
    subs r2, #1
    bne again
    pop {r4}
done:
    bx lr
