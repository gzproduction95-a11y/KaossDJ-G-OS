/* Fixed-sector recovery worker. Built for an offline Cortex-M4 service model.
 * The reference is read-only program data: 16 neighbor bytes, 4096 factory
 * bytes, 16 neighbor bytes. The USB interface never supplies an address or data.
 * Called by one foreground owner, with a monotonically increasing millisecond clock.
 * The USB handler only raises request and takes status snapshots. */
#include <stdint.h>
#include <stddef.h>

#if !defined(RECOVERY_REFERENCE) || !defined(RECOVERY_STATE)
#error Provide the fixed reference and state locations for this build
#endif
#if defined(RESIDENT_INSTALL) && !defined(RECOVERY_RESIDENT)
#error Resident installation uses the packed-sector worker
#endif
#if defined(RECOVERY_MASTER) && !defined(RECOVERY_RESIDENT)
#error Master recovery uses the packed-sector worker
#endif

enum phase { IDLE, STARTING, SCAN, ERASE, ERASE_WAIT, BLANK_CHECK,
             COPY, PROGRAM_WAIT, PAGE_CHECK, FINAL_CHECK, RESTORED, FAILED };
enum error { OK, MODE, REFERENCE, BUSY_TIMEOUT, PROTECTION, IDENTITY,
             NEIGHBOR, ENABLE, ERASE_VERIFY, PROGRAM_VERIFY, BAD_STATE, GEOMETRY, NOT_FACTORY };
enum { page_size = 256, page_count = 16, border = 16, timeout_ms = 1000 };
struct job {
    volatile uint32_t request, phase, page, error;
    uint32_t wait_start, needs_erase;
#ifdef FIXED_RECORDING_INSTALL
    uint32_t source_crc;
#endif
#ifdef RECOVERY_THREE
    volatile uint32_t sector;
#endif
#ifdef RESIDENT_INSTALL
    uint32_t source_crc, source_flags;
#endif
#ifdef PROVISION_STREAM
    uint32_t source_crc;
    volatile uint32_t restore, words;
#endif
};
_Static_assert(offsetof(struct job, error) == 12, "USB status ABI");

#define INLINE static inline __attribute__((always_inline))
#define VOID_FN(at) ((void (*)(void))(at))
#define STOCK_READ ((void (*)(uint32_t, uint32_t, uint8_t *))0xd7f5)
#define STOCK_ID ((void (*)(uint8_t *))0xd7d1)
#define STATUS ((uint32_t (*)(void))0xd88d)
#define BYTE ((uint32_t (*)(uint32_t))0xd35f)
#include "recovery_geometry.h"

INLINE void fail(struct job *s, enum error why) {
    s->error = why;
    s->phase = FAILED;
}

INLINE void command(uint8_t opcode) {
    VOID_FN(0xd34d)();
    BYTE(opcode);
    VOID_FN(0xd38d)();
}

INLINE int equal(const uint8_t *a, const uint8_t *b, unsigned n) {
    while (n--)
        if (*a++ != *b++)
            return 0;
    return 1;
}

#if defined(FIXED_RECORDING_INSTALL) || defined(RECOVERY_THREE)
/* Separate simulator-only installer. Its compiled data is one specific
 * disabled-by-default audio layout. Partial or unknown sources go to the
 * separate factory recovery service. The USB host supplies no flash bytes. */
static uint32_t advance_crc(uint32_t crc, const uint8_t *p, unsigned size) {
    while (size--) {
        crc ^= *p++;
        for (unsigned bit = 0; bit < 8; ++bit)
            crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1)));
    }
    return crc;
}
#endif

#ifdef FIXED_RECORDING_INSTALL
INLINE int reference_intact(const uint8_t *p) {
    return ~advance_crc(0xffffffffu, p, page_size * page_count + 2 * border) == 0xc624a57au;
}
#elif !defined(RECOVERY_THREE)
INLINE int reference_intact(const uint8_t *p) {
    /* Accidental corruption check on immutable data; the complete original is
     * independently pinned by SHA-256 at build time. */
    uint32_t crc = 0xffffffffu;
    for (unsigned i = 0; i < page_size * page_count + 2 * border; ++i) {
        crc ^= p[i];
        for (unsigned bit = 0; bit < 8; ++bit)
            crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1)));
    }
    return (~crc) == 0x01ae435fu;
}
#endif

#ifdef RECOVERY_THREE
#ifdef PROVISION_STREAM
#ifdef PROVISION_TABLE
enum { last_sector = PROVISION_LAST };

INLINE uint32_t sector_base(unsigned index) {
    return (uint32_t)((const uint8_t *)PROVISION_TABLE)[index] << 12;
}
#else
enum { last_sector = 5 };

INLINE uint32_t sector_base(unsigned index) {
    if (index == 0) return 0x1c000u;
    if (index == 1) return 0x1f000u;
    if (index == 2) return 0x55000u;
    if (index == 3) return 0x6f000u;
    if (index == 4) return 0x70000u;
    return 0x80000u;
}
#endif

INLINE const uint8_t *reference_at(unsigned index, unsigned offset) {
    (void)index;
    return (const uint8_t *)(RECOVERY_REFERENCE + offset - border);
}

#elif defined(RECOVERY_RESIDENT)
enum { reference_extent = page_size*page_count+2*border };
#ifdef RECOVERY_MASTER
enum { last_sector = 5, checks_address = 0x5110, factory_crc_address = 0x5128, base_header_size = 40 };
#else
enum { last_sector = 4, checks_address = 0x510c, factory_crc_address = 0x5120, base_header_size = 32 };
#endif
#define DECODED ((uint8_t *)0x20002d00u)
#ifdef RESIDENT_INSTALL
enum { bank_three = 0x7900, bank_four_offset = 0x2d50,
       header_size = base_header_size + 4*(last_sector+1) };
#else
enum { bank_three = 0x7800, bank_four_offset = 0x2e50, header_size = base_header_size };
#endif
enum { bank_four_end = bank_four_offset + 0x210 };
#if defined(RECOVERY_MASTER) && defined(RESIDENT_INSTALL)
enum { bank_five_end = bank_four_end + 0x3bc, packed_end = bank_five_end + 0x70 };
#else
enum { packed_end = bank_four_end };
#endif

INLINE uint32_t sector_base(unsigned index) {
    if (index == 0) return 0x1c000u;
    if (index == 1) return 0x1f000u;
    if (index == 2) return 0x55000u;
    if (index == 3) return 0x6f000u;
#ifdef RECOVERY_MASTER
    if (index == 5) return 0x80000u;
#endif
    return 0x70000u;
}

static unsigned packed_byte(unsigned offset) {
    if (offset < 0xe10) return *(const uint8_t *)(0x5100u+offset);
    if (offset < 0x1e30) return *(const uint8_t *)(0x6000u+offset-0xe10);
    if (offset < bank_four_offset) return *(const uint8_t *)(bank_three+offset-0x1e30);
#if defined(RECOVERY_MASTER) && defined(RESIDENT_INSTALL)
    if (offset >= bank_five_end) return *(const uint8_t *)(0xf660u+offset-bank_five_end);
    if (offset >= bank_four_end) return *(const uint8_t *)(0xe620u+offset-bank_four_end);
#endif
    return *(const uint8_t *)(0xf300u+offset-bank_four_offset);
}

static unsigned run_length(unsigned *offset, unsigned last, unsigned length) {
    if (length == 15) {
        unsigned extension;
        do {
            if (*offset == last || length > reference_extent)
                return reference_extent+1;
            extension = packed_byte((*offset)++);
            length += extension;
        } while (extension == 255);
    }
    return length;
}

static int decode_reference(unsigned index) {
    const uint16_t *offsets = (const uint16_t *)0x5100u;
    const uint32_t *checks = (const uint32_t *)checks_address;
    unsigned in = offsets[index], last = offsets[index+1], out = 0;
    if (in < header_size || in >= last || last > packed_end)
        return 0;
    while (in < last) {
        unsigned token = packed_byte(in++);
        unsigned literals = run_length(&in,last,token>>4);
        if (literals > last-in || literals > reference_extent-out)
            return 0;
        while (literals--)
            DECODED[out++] = packed_byte(in++);
        if (in == last)
            break;
        if (last-in < 2)
            return 0;
        unsigned distance = packed_byte(in) | (packed_byte(in+1)<<8);
        in += 2;
        unsigned match = run_length(&in,last,token&15)+4;
        if (!distance || distance > out || match > reference_extent-out)
            return 0;
        while (match--) {
            DECODED[out] = DECODED[out-distance];
            ++out;
        }
    }
    return out == reference_extent &&
           ~advance_crc(0xffffffffu,DECODED,reference_extent) == checks[index];
}

INLINE const uint8_t *reference_at(unsigned index, unsigned offset) {
    (void)index;
    return DECODED+offset;
}

static int reference_verified(unsigned i, uint8_t *buf) {
    if (!decode_reference(i))
        return REFERENCE;
    uint32_t base = sector_base(i);
    /* At the shared edge of the two adjacent target sectors, both bytes
       belong to the restore plan and may be torn. Each page gets verified. */
    if (i != 4) {
        STOCK_READ(base-border,border,buf);
        if (!equal(buf,DECODED,border)) return NEIGHBOR;
    }
    if (i != 3) {
        STOCK_READ(base+page_size*page_count,border,buf);
        if (!equal(buf,DECODED+reference_extent-border,border)) return NEIGHBOR;
    }
    return OK;
}
#else
enum { last_sector = 2 };
/* All three original sectors are pinned at build time. The USB request has
 * no selector. The third reference is split on a page boundary. */
INLINE uint32_t sector_base(unsigned index) {
    return index == 0 ? 0x70000u : index == 1 ? 0x74000u : 0x7f000u;
}

INLINE const uint8_t *reference_at(unsigned index, unsigned offset) {
    if (index == 0)
        return (const uint8_t *)(RECOVERY_REFERENCE + offset);
    if (index == 1)
        return (const uint8_t *)(0x7800u + offset);
    if (offset < 0xe10)
        return (const uint8_t *)(0x5100u + offset);
    return (const uint8_t *)(0xf300u + offset - 0xe10);
}

static int reference_verified(unsigned i, uint8_t *buf) {
    const unsigned extent = page_size * page_count + 2 * border;
    const unsigned split = i == 2 ? 0xe10u : extent;
    uint32_t crc = advance_crc(0xffffffffu, reference_at(i,0), split);
    if (i == 2)
        crc = advance_crc(crc, reference_at(i,split), extent-split);
    const uint32_t expected = i == 0 ? 0x01ae435fu : i == 1 ? 0x24992fc7u : 0xdb8227a7u;
    if (~crc != expected)
        return REFERENCE;
    const uint32_t base = sector_base(i);
    STOCK_READ(base-border,border,buf);
    STOCK_READ(base+page_size*page_count,border,buf+border);
    if (!equal(buf,reference_at(i,0),border) ||
        !equal(buf+border,reference_at(i,extent-border),border))
        return NEIGHBOR;
    return OK;
}
#endif
#endif

INLINE int idle_status(struct job *s, uint32_t now) {
    unsigned status = STATUS() & 0xff;
    if (status & 1) {
        if (now - s->wait_start >= timeout_ms)
            fail(s, BUSY_TIMEOUT);
        return 0;
    }
    if (status & ~3u) {
        fail(s, PROTECTION); /* Preserve the device's protection settings. */
        return 0;
    }
    if (status & 2) {
        /* Also remove a stale volatile WEL if power stayed on after USB loss. */
        command(0x04);
        if ((STATUS() & 0xff) != 0) {
            fail(s, ENABLE);
            return 0;
        }
    }
    return 1;
}

INLINE int prepare_write(struct job *s) {
    if ((STATUS() & 0xff) != 0) {
        fail(s, PROTECTION);
        return 0;
    }
    VOID_FN(0xd83d)();        /* Factory WREN. */
    unsigned status = STATUS() & 0xff;
    if (status == 2)
        return 1;
    if ((status & 3) == 2)
        command(0x04);
    fail(s, ENABLE);
    return 0;
}

INLINE void issue(struct job *s, uint32_t base, int erase, const uint8_t *wanted, uint32_t now) {
    /* The caller bounds page before reaching this point. Every transaction is
     * constrained again by its hard-coded high address byte and page selector. */
    if (!prepare_write(s))
        return;
    unsigned page = erase ? 0 : s->page;
    VOID_FN(0xd34d)();
    BYTE(erase ? 0x20 : 0x02);
    BYTE(base >> 16);
    BYTE(((base >> 8) & 0xf0u) | (page & 15u));
    BYTE(0);
    if (!erase)
        for (unsigned i = 0; i < page_size; ++i)
            BYTE(wanted[i]);
    VOID_FN(0xd38d)();
    s->wait_start = now;
    s->phase = erase ? ERASE_WAIT : PROGRAM_WAIT;
}

void restore_tick(uint32_t now) {
    struct job *s = (struct job *)RECOVERY_STATE;
    uint8_t buf[page_size];
    if ((s->phase == IDLE && s->request != 1) || s->phase == RESTORED || s->phase == FAILED)
        return;
    if (*(const volatile uint8_t *)0x20002400 != 0x53 ||
        (*(const volatile uint8_t *)0x20002b28 & 8)) {
        fail(s, MODE);
        return;
    }
    unsigned page = s->page;
    if (s->phase != IDLE && page >= page_count) {
        fail(s, BAD_STATE);
        return;
    }
#ifdef RECOVERY_THREE
#ifdef PROVISION_STREAM
    unsigned index = s->sector;
#else
    unsigned index = s->phase == IDLE ? 0 : s->sector;
#endif
    if (index > last_sector) {
        fail(s,BAD_STATE);
        return;
    }
    const uint32_t base = sector_base(index);
    const uint8_t *wanted = reference_at(index, border + page * page_size);
#else
    const uint32_t base = 0x70000u;
    const uint8_t *reference = (const uint8_t *)RECOVERY_REFERENCE;
    const uint8_t *gold = reference + border;
    const uint8_t *wanted = gold + page * page_size;
#endif
    if (s->phase == IDLE) {
        s->phase = STARTING;  /* Publish ownership before clearing the one-shot request. */
        s->request = 0;
        s->page = s->error = s->needs_erase = 0;
#ifdef FIXED_RECORDING_INSTALL
        s->source_crc = 0xffffffffu;
#endif
        s->wait_start = now;
#ifdef PROVISION_STREAM
        const uint32_t *checks = (const uint32_t *)PROVISION_CHECKS;
        if (s->restore > 1 || s->words != 1025 ||
            ~advance_crc(0xffffffffu,reference_at(index,border),page_size * page_count) !=
                checks[2*index+s->restore]) {
            fail(s,REFERENCE);
            return;
        }
        s->source_crc = 0xffffffffu;
#elif defined(RECOVERY_THREE)
        s->sector = 0;
#ifdef RESIDENT_INSTALL
        s->source_flags = 3; /* Still compatible with factory and with the complete target. */
#endif
#else
        if (!reference_intact(reference)) {
            fail(s, REFERENCE);
            return;
        }
#endif
        return;
    }
    if (s->phase == STARTING) {
        if (!idle_status(s, now))
            return;
#ifdef RESIDENT_INSTALL
        if (index == 0 && page == 0)
#endif
        {
            STOCK_ID(buf);
            if (buf[0] != 0xc2 || buf[1] != 0x20 || buf[2] != 0x15) {
                fail(s, IDENTITY);
                return;
            }
            if (!geometry_ok()) {
                fail(s, GEOMETRY);
                return;
            }
        }
#ifdef RESIDENT_INSTALL
        if (page == 0) {
            enum error result = reference_verified(index,buf);
            if (result != OK) {
                fail(s,result);
                return;
            }
            s->source_crc = 0xffffffffu;
        }
        STOCK_READ(base + page*page_size,page_size,buf);
        s->source_crc = advance_crc(s->source_crc,buf,page_size);
        if (!equal(buf,wanted,page_size))
            s->source_flags &= ~2u;
        if (page+1 < page_count) {
            s->page = page+1;
            return;
        }
        const uint32_t *factory_crc = (const uint32_t *)factory_crc_address;
        if (~s->source_crc != factory_crc[index])
            s->source_flags &= ~1u;
        if (!s->source_flags) {
            fail(s,NOT_FACTORY);
            return;
        }
        s->page = 0;
        if (index < last_sector) {
            s->sector = index+1;
            return;
        }
        if (s->source_flags & 2u) {
            s->phase = RESTORED;
            return;
        }
        s->sector = 0;
#elif defined(PROVISION_STREAM)
        /* Keep the host's full sector staged until final verification. */
#elif defined(RECOVERY_THREE)
        enum error result = reference_verified(index,buf);
        if (result != OK) {
            fail(s,result);
            return;
        }
        if (index < last_sector) {
            s->sector = index+1;
            return;
        }
        s->sector = 0;
#else
        STOCK_READ(base - border, border, buf);
        STOCK_READ(base + page_size * page_count, border, buf + border);
        if (!equal(buf, reference, border) ||
            !equal(buf + border, gold + page_size * page_count, border)) {
            fail(s, NEIGHBOR);
            return;
        }
#endif
        s->phase = SCAN;
        return;
    }
#ifdef RECOVERY_RESIDENT
    if (s->phase == SCAN && page == 0 && !decode_reference(index)) {
        fail(s,REFERENCE);
        return;
    }
#endif
    if (s->phase == ERASE_WAIT || s->phase == PROGRAM_WAIT) {
        if (idle_status(s, now))
            s->phase = s->phase == ERASE_WAIT ? BLANK_CHECK : PAGE_CHECK;
        return;
    }
    if (s->phase == ERASE) {
        issue(s, base, 1, wanted, now);
        return;
    }
    STOCK_READ(base + page * page_size, page_size, buf);
    switch (s->phase) {
    case SCAN:
#ifdef PROVISION_STREAM
        if (!s->restore) {
            const uint32_t *checks = (const uint32_t *)PROVISION_CHECKS;
            s->source_crc = advance_crc(s->source_crc,buf,page_size);
            if (page+1 == page_count && ~s->source_crc != checks[2*index+1] &&
                (s->needs_erase || !equal(buf,wanted,page_size))) {
                fail(s,NOT_FACTORY);
                return;
            }
        }
#endif
#ifdef FIXED_RECORDING_INSTALL
        s->source_crc = advance_crc(s->source_crc, buf, page_size);
        if (page + 1 == page_count && ~s->source_crc != 0xeaf97d36u &&
            (s->needs_erase || !equal(buf, wanted, page_size))) {
            fail(s, NOT_FACTORY);
            return;
        }
#endif
        if (!equal(buf, wanted, page_size))
            s->needs_erase = 1;
        break;
    case BLANK_CHECK:
        for (unsigned i = 0; i < page_size; ++i)
            if (buf[i] != 0xff) {
                fail(s, ERASE_VERIFY);
                return;
            }
        break;
    case COPY:
        if (!equal(buf, wanted, page_size)) {
            /* Macronix PM1548 calls for an erased page before programming.
             * A torn previous program may leave bits that still read as ones. */
            for (unsigned i = 0; i < page_size; ++i)
                if (buf[i] != 0xff) {
                    fail(s, ERASE_VERIFY);
                    return;
                }
            issue(s, base, 0, wanted, now);
            return;
        }
        break;
    case PAGE_CHECK:
    case FINAL_CHECK:
        if (!equal(buf, wanted, page_size)) {
            fail(s, PROGRAM_VERIFY);
            return;
        }
        break;
    default:
        fail(s, BAD_STATE);
        return;
    }
    if (s->phase == PAGE_CHECK)
        s->phase = COPY;
    if (page + 1 < page_count) {
        s->page = page + 1;
        return;
    }
    s->page = 0;
    switch (s->phase) {
    case SCAN:        s->phase = s->needs_erase ? ERASE : FINAL_CHECK; break;
    case BLANK_CHECK: s->phase = COPY; break;
    case COPY:        s->phase = FINAL_CHECK; break;
    case FINAL_CHECK:
#if defined(RECOVERY_THREE) && !defined(PROVISION_STREAM)
        if (index < last_sector) {
            s->sector = index+1;
            s->needs_erase = 0;
            s->phase = SCAN;
            break;
        }
#endif
        s->phase = RESTORED;
        break;
    default:          fail(s, BAD_STATE); break;
    }
}
