/* Offline Cortex-M4 prototype. The linker location and mailbox SRAM are caller supplied.
 * The caller zeroes the entire mailbox before arming it. Only the UART poller produces
 * frames. One external reader acknowledges the published generation after copying it. */
#include <stdint.h>
#include <stddef.h>

#ifndef TRACE_MAILBOX_ADDRESS
#error Define TRACE_MAILBOX_ADDRESS for the current layout
#endif

enum { max_frame = 39, trace_magic = 0x4b445258, signature_bytes = 11 };
struct mailbox {
    uint32_t magic;
    uint32_t published;
    uint32_t acknowledged;
    uint32_t wire_length;
    uint32_t duplicates;
    uint32_t busy;
    uint32_t malformed;
    uint32_t conflicts;
    uint32_t fill;
    uint8_t wire[max_frame];
    uint8_t staging[max_frame];
};
_Static_assert(offsetof(struct mailbox, wire) == 36, "mailbox ABI");
_Static_assert(sizeof(struct mailbox) == 116, "mailbox ABI");

/* A foreign SysEx must never count as a project diagnostic. */
static inline int is_trace(const volatile uint8_t *p) {
    return p[0] == 0xf0 && p[1] == 0x42 && p[2] == 0x21 && p[3] == 0x78
        && p[4] == 0x7f && p[5] == 0x72 && p[6] == 0x7f
        && p[7] == 0x4b && p[8] == 0x44 && p[9] == 1 && p[10] == 1;
}

static inline uint32_t u21(const volatile uint8_t *p) {
    return p[0] | ((uint32_t)p[1] << 7) | ((uint32_t)p[2] << 14);
}

static inline int valid(const volatile uint8_t *p, uint32_t n) {
    /* n includes F0 and F7. Each group of 1..7 raw bytes adds one MSB mask. */
    if (n < 25 || n > max_frame || p[n - 2] != 0)
        return 0;
    uint32_t count = p[19];
    if (count == 0 || count > 14 || n != 23u + count + (count > 7 ? 2u : 1u))
        return 0;
    if (u21(p + 13) + count > u21(p + 16))
        return 0;
    if (count < 7 && p[20] >= (1u << count))
        return 0;
    if (count > 7 && p[28] >= (1u << (count - 7)))
        return 0;
    uint32_t sum = 0;
    for (uint32_t i = 7; i < n - 2; ++i)
        sum += p[i];
    return (sum & 127) == 0;
}

static inline void publish(volatile struct mailbox *m, uint32_t n) {
    if (!valid(m->staging, n)) {
        ++m->malformed;
        return;
    }
    if (m->published != m->acknowledged) {
        /* Same session and starting offset imply the same fragment, including total. */
        for (uint32_t i = 11; i < 16; ++i) {
            if (m->wire[i] != m->staging[i]) {
                ++m->busy;
                return;
            }
        }
        if (n == m->wire_length) {
            uint32_t i = 16;
            while (i < n && m->wire[i] == m->staging[i])
                ++i;
            if (i == n) {
                ++m->duplicates;
                return;
            }
        }
        ++m->conflicts;
        return;
    }
    for (uint32_t i = 0; i < n; ++i)
        m->wire[i] = m->staging[i];
    m->wire_length = n;
    __asm__ volatile("dmb" ::: "memory");
    ++m->published;
}

static inline void observe(volatile struct mailbox *m, uint8_t b) {
    uint32_t n = m->fill;
    if (b >= 0xf8)
        return; /* Realtime MIDI bytes may occur inside an otherwise valid SysEx. */
    if (b == 0xf0) {
        if (n >= signature_bytes)
            ++m->malformed;
        m->staging[0] = b;
        m->fill = 1;
        return;
    }
    if (n == 0)
        return;
    if (b == 0xf7 && n >= signature_bytes && n < max_frame) {
        m->staging[n] = b;
        publish(m, n + 1);
        m->fill = 0;
        return;
    }
    if (b >= 0x80 || n >= max_frame - 1) {
        if (n >= signature_bytes)
            ++m->malformed;
        m->fill = 0;
        return;
    }
    m->staging[n] = b;
    ++n;
    m->fill = n == signature_bytes && !is_trace(m->staging) ? 0 : n;
}

/* Same arguments as the stock 0xb6b8 parser. 0xb988 is its UART-only call site.
 * Every byte still reaches the original parser once and in the original order. */
void trace_uart_byte(void *parser, uint32_t byte, uint32_t source) {
    volatile struct mailbox *m = (volatile struct mailbox *)TRACE_MAILBOX_ADDRESS;
    if (source == 2 && *(const volatile uint8_t *)0x20000e70 == 0
            && m->magic == trace_magic)
        observe(m, (uint8_t)byte);
    typedef void (*stock_parser)(void *, uint32_t, uint32_t);
    ((stock_parser)0xb6b9)(parser, byte, source);
}
