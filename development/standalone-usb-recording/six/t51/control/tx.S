/* B50C..B543 inclusive, T5 MIDI byte producer only. An unavailable
   USB MIDI receiver must not block local Standalone volume updates.
   The Controller retains both factory queue pumps. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
tx:
    push {r0,r1,r4,r5,r6,lr}
    pop {r4,r5}             /* r4=bytes r5=count */
    cbz r5, done
    ldr r0, [pc,#0x1a0]     /* b512 -> b6b4 */
    ldrb r0,[r0]
    cbz r0, done
    ldr r6,[pc,#0x190]     /* b518 -> b6ac */
again:
    bl tx+(0xb4e8-0xb50c)
    cmp r5,r0
    bls send
    sub.w r0,r6,#0x1ca0
    ldrb r0,[r0,#16]       /* 20002b00 - 1ca0 + 10 = 20000e70 */
    cbz r0, done
    bl tx+(0xb2e8-0xb50c)
    bl tx+(0xb33c-0xb50c)
    b again
send:
    ldrb r1,[r4],#1
    mov r0,r6
    bl tx+(0xb4ba-0xb50c)
    subs r5,#1
    bne send
done:
    pop {r4,r5,r6,pc}
