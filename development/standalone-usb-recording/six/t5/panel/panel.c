#include <stdbool.h>
#include <stdint.h>

#define U8(address) (*(volatile uint8_t *)(address))
#define U32(address) (*(volatile uint32_t *)(address))
#define NATIVE_PACKET ((void (*)(const uint8_t *, unsigned))0xc7a3)
#define NATIVE_CC ((void (*)(unsigned, unsigned))0x5d67)
#define TICKS U32(0x20004364)
#define PROGRAM U8(0x20000e71)
#define HOLD (U8(0x20000f0b)&1u)
#define ASSIGN_TICKS 2400u
#define INPUT_FX 86u
#define BIT(n) (1u << (n))

enum { CENTRAL, LEFT, RIGHT, FIRST_KEY };
enum { IDLE, NATIVE, FRAMED };

struct Wheel {
    uint8_t angle;
    uint8_t fine;                       /* two subdivisions per X unit */
    uint8_t pitch;
    bool down;
};

struct Assignment {
    uint32_t tick[2];
    uint8_t source[2];                  /* zero means no assignment */
    uint8_t index[2];
};

struct Voice {
    uint8_t source;
    uint8_t program;                    /* one based, zero means inactive */
};

struct Panel {
    uint16_t active;
    uint8_t owner;                      /* one transport key owns central XY */
    uint8_t central;
    bool pad;
    bool pad_blocked;
    bool pad_reseed;
    bool initialized;
    uint8_t x, y;                       /* live pad position, incl. while borrowed */
    uint8_t programs[14];               /* native program + 1, zero means empty */
    struct Voice voice[2];
    struct Wheel wheel[2];
    struct Assignment assign;
};

_Static_assert(sizeof(struct Panel) <= 48, "panel workspace");

static struct Panel *const panel = (struct Panel *)PANEL_STATE;

static void initialize(void)
{
    if (panel->initialized)
        return;
    panel->x = panel->y = 64;
    panel->wheel[0].pitch = panel->wheel[1].pitch = 64;
    panel->programs[0] = 52;
    panel->programs[1] = 34;
    panel->programs[2] = 14;
    panel->programs[3] = 1;
    panel->programs[4] = 75;
    panel->programs[5] = 42;
    panel->programs[6] = 63;
    panel->programs[7] = 48;
    panel->initialized = true;
}

/* Emit original UART commands through the untouched sender. The T5 header
   and fields use a local packet directly to avoid reentering panel_packet. */
static __attribute__((noinline)) void cc(unsigned control, unsigned value)
{
    uint8_t bytes[3] = {0xb6, control, value};
    NATIVE_PACKET(bytes, 3);
}

static bool room(unsigned mask)
{
    return !(mask & (mask - 1));
}

static bool duplicate(unsigned program)
{
    return panel->voice[0].program == program || panel->voice[1].program == program;
}

static void engage(unsigned source, unsigned program)
{
    struct Voice *voice = &panel->voice[panel->voice[0].program != 0];
    voice->source = source;
    voice->program = program;
    panel->active |= BIT(source);
}

static void forget(unsigned source)
{
    for (unsigned slot = 0; slot < 2; ++slot)
        if (panel->voice[slot].source == source)
            panel->voice[slot].program = 0;
    panel->active &= ~BIT(source);
}

static __attribute__((noinline)) void frame(unsigned header, unsigned program,
                                            unsigned x, unsigned y)
{
    uint8_t bytes[] = {0xb6, 0x78, header, 0xb6, 0x0c, x,
                       0xb6, 0x0d, y, 0xb6, 0x0e, program};
    NATIVE_PACKET(bytes, program < 120 ? 12 : 9);
}

static void start(unsigned source, unsigned program, unsigned x, unsigned y)
{
    engage(source, program + 1);
    frame(1 + source, program, x, y);
}

static void position(unsigned source, unsigned x, unsigned y)
{
    frame(0x21 + source, 120, x, y);
}

static void stop(unsigned source)
{
    if (!(panel->active & BIT(source)))
        return;
    forget(source);
    cc(0x78, 0x11 + source);
    if (panel->owner == source) {
        panel->owner = 0;
        panel->pad_blocked = panel->pad;
    }
}

static void release_central(void)
{
    if (panel->central == FRAMED)
        stop(CENTRAL);
    if (panel->central == NATIVE)
        forget(CENTRAL);
    panel->central = IDLE;
}

static void stop_dynamic(void)
{
    for (unsigned source = LEFT; source <= 8; ++source)
        stop(source);
    if (panel->central == FRAMED) {
        release_central();
        panel->pad_blocked = panel->pad;
    }
}

static void select_program(unsigned program)
{
    if (program > INPUT_FX)
        stop_dynamic();
    if (panel->central != NATIVE)
        return;
    for (unsigned slot = 0; slot < 2; ++slot) {
        struct Voice *voice = &panel->voice[slot];
        if (voice->program) {
            if (voice->source == CENTRAL)
                voice->program = program;
            else if (voice->program == program)
                stop(voice->source);
        }
    }
}

/* Call sites 0x6428 (central coordinates), 0x65e4 (the factory's
   final touch gate), 0x7532 (program change), and 0x5d7a (HOLD). In particular, T4's beat
   service can raise the gate without a fresh panel event. */
void panel_packet(const uint8_t *bytes, unsigned count)
{
    if (bytes[0] == 0xc6 && count == 2)
        select_program(bytes[1] + 1);
    if (bytes[0] == 0xb6 && count == 3) {
        unsigned control = bytes[1], value = bytes[2];
        if (control == 0x5f && !value && !panel->pad)
            release_central();
        if (control == 0x0c || control == 0x0d) {
            initialize();
            if (control == 0x0c)
                panel->x = value;
            else
                panel->y = value;
            if (panel->owner) {
                panel->pad_reseed = true;
                position(panel->owner, panel->x, panel->y);
                return;
            }
            if (panel->pad_blocked || (panel->active && panel->central == IDLE)) {
                panel->pad_reseed = true;
                return;
            }
            if (panel->central == FRAMED) {
                panel->pad_reseed = true;
                position(CENTRAL, panel->x, panel->y);
                return;
            }
        }
        if (control == 0x5c) {
            initialize();
            if (!value) {
                bool native = panel->central == NATIVE;
                bool framed = panel->central == FRAMED;
                if (!HOLD)
                    release_central();
                if (framed || (!native && (panel->owner || panel->pad_blocked)))
                    return;
            } else {
                if (panel->owner || panel->pad_blocked)
                    return;
                if (panel->central == FRAMED)
                    return;
                if (!panel->active) {
                    panel->central = NATIVE;
                    engage(CENTRAL, PROGRAM + 1);
                } else if (panel->central == IDLE) {
                    unsigned program = PROGRAM;
                    if (program < INPUT_FX && room(panel->active) && !duplicate(program + 1)) {
                        panel->central = FRAMED;
                        start(CENTRAL, program, panel->x, panel->y);
                    } else {
                        panel->pad_blocked = true;
                    }
                    return;
                }
                if (panel->pad_reseed) {
                    panel->pad_reseed = false;
                    cc(0x0c, panel->x);
                    cc(0x0d, panel->y);
                }
            }
        }
    }
    NATIVE_PACKET(bytes, count);
}

static unsigned quarter(unsigned side, unsigned angle)
{
    /* Captured top centers. The clockwise 3 o'clock anchors confirm
       direction on both sides. The other two centers are estimated. */
    unsigned from_top = angle + 255 + 32 - (side ? 102 : 93);
    if (from_top >= 255)
        from_top -= 255;
    return from_top >> 6;
}

static void adjust_wheel(unsigned side, unsigned key, unsigned value)
{
    unsigned source = LEFT + side;
    struct Wheel *wheel = &panel->wheel[side];
    unsigned old = wheel->fine >> 1;
    unsigned old_y = wheel->pitch;
    if (key == 0x22 || key == 0x51) {
        wheel->pitch = value;
    } else {
        int delta = (int)value - wheel->angle;
        if (delta > 127)
            delta -= 255;
        if (delta < -127)
            delta += 255;
        wheel->angle = value;
        if (wheel->down) {
            int fine = wheel->fine + delta;
            if (fine < 0)
                fine = 0;
            if (fine > 254)
                fine = 254;
            wheel->fine = fine;
        }
    }
    unsigned x = wheel->fine >> 1;
    if ((panel->active & BIT(source)) && (old != x || old_y != wheel->pitch))
        position(source, x, wheel->pitch);
}

static void start_target(unsigned source, unsigned program, unsigned side)
{
    if (!program || PROGRAM >= INPUT_FX || duplicate(program))
        return;
    if (source <= RIGHT) {
        if (room(panel->active))
            start(source, program - 1, 64, panel->wheel[side].pitch);
    } else if (!panel->owner) {
        bool replace = panel->central != IDLE && !HOLD;
        if (!room(panel->active & ~(unsigned)replace))
            return;
        if (replace) {
            if (panel->central == NATIVE)
                cc(0x5c, 0);
            release_central();
        }
        panel->owner = source;
        start(source, program - 1, panel->pad ? panel->x : 64,
              panel->pad ? panel->y : 64);
    }
}

static void target(unsigned side, unsigned source, unsigned index, bool down)
{
    struct Assignment *pending = &panel->assign;
    uint32_t shift = BIT(side ? 26 : 1);
    bool shifted = U32(0x20001ba4) & shift;
    if (down) {
        if (shifted) {
            pending->source[side] = source;
            pending->tick[side] = TICKS;
            pending->index[side] = index;
        } else {
            start_target(source, panel->programs[index], side);
        }
    } else {
        if (pending->source[side] == source) {
            if (shifted && TICKS - pending->tick[side] >= ASSIGN_TICKS && PROGRAM < INPUT_FX)
                panel->programs[pending->index[side]] = PROGRAM + 1;
            pending->source[side] = 0;
        }
        stop(source);
    }
}

/* Enter through the existing validated Standalone guard. All native
   events keep flowing, including events which have no Standalone action. */
void panel_event(uint32_t event)
{
    unsigned key = (event >> 8) & 255;
    unsigned value = event >> 24;
    initialize();
    if (key == 7) {
        if (value && !panel->pad)
            panel->pad_blocked = false;
        panel->pad = value != 0;
    } else if (key == 0x27 || key == 0x56) {
        unsigned side = key == 0x56;
        struct Wheel *wheel = &panel->wheel[side];
        if (wheel->down != (value != 0)) {
            wheel->down = value != 0;
            wheel->fine = 128;
            target(side, LEFT + side, side * 4 + quarter(side, wheel->angle), wheel->down);
        }
    } else if (key == 0x28 || key == 0x57 || key == 0x22 || key == 0x51) {
        adjust_wheel(key == 0x57 || key == 0x51, key, value);
    } else if ((key >= 0x40 && key <= 0x42) || (key >= 0x6f && key <= 0x71)) {
        unsigned side = key >= 0x6f;
        unsigned offset = key - (side ? 0x6f : 0x40) + 3 * side;
        target(side, FIRST_KEY + offset, 8 + offset, value != 0);
    } else if (!value && (key == 0x3f || key == 0x6e)) {
        panel->assign.source[key == 0x6e] = 0;
    }
    ((void (*)(uint32_t))T4_PANEL_EVENT)(event);
}
