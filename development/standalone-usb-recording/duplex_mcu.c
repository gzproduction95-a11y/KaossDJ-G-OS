#include "duplex_input.c"

#define U8(address) (*(volatile uint8_t *)(address))
#define U16(address) (*(volatile uint16_t *)(address))
#define U32(address) (*(volatile uint32_t *)(address))
#define STOCK_FN(type, address) ((type)(address))

enum {
    AUDIO_STATE = 0x20001c00,
    SESSION = 0x20004a00,
    PANEL_KEYS = 0x20001ba4,
    SOURCE_MODE_KEY = 1u << 8,
    USB_CONFIGURED = 0x20004338,
    PLAYBACK_ALTERNATE = 0x20004347,
    CAPTURE_ALTERNATE = 0x20004348,
    USB_SETUP = 0x20002698,
    DISPLAY_PTR = 0x20002a00,
    TIMER_TICK = 0x20004364,
};

struct DuplexState {
    uint32_t initialized;
    struct Playback playback;
    struct TempoClock clock;
#ifdef DUAL_DECK
    uint8_t sources, combo, fx_set;
#ifdef BEAT_PANEL
    uint8_t mode, preview, pending, held, beat, out_pulse;
    uint32_t due, fraction, tap[4];
#endif
#else
    struct SourceButton button;
#endif
    uint32_t display_until, previous_display, display[10], phase_until;
    uint16_t previous_bpm;
    uint8_t spp_bytes, spp_low;
    bool was_playing, phase_sent;
};

// The factory playback queue occupies 0x20002b4c–0x2000334b.
// Standalone uses its capture callback and never calls the stock USB
// playback ring. Maintenance and Controller use their original memory map.
static struct DuplexState *const state = (struct DuplexState *)0x20002b4c;
_Static_assert(sizeof(struct DuplexState) <= 2048, "playback state exceeds stock ring storage");

static void initialize_once(void)
{
    if (state->initialized == 0x44555032)
        return;
    uint32_t *words = (uint32_t *)state;
#ifdef SIX_TEST
    _Static_assert(sizeof(*state) <= 0x3200-0x2b4c,"meter overlap");
    for (unsigned i = 0; i < 2048/4; ++i)
#else
    for (unsigned i = 0; i < sizeof(*state)/4; ++i)
#endif
        words[i] = 0;
    state->initialized = 0x44555032;
}

#ifdef BEAT_PANEL
#include "beat/panel.inc"
#elif defined(DUAL_DECK)
#include "dualdeck/panel.inc"
#else
static void show_source(uint32_t tick)
{
    if (U32(DISPLAY_PTR) != (uintptr_t)state->display)
        state->previous_display = U32(DISPLAY_PTR);
    // The scanner reads right to left. Photos confirm segment e uses
    // 0x08 and d uses 0x10 on this panel.
    uint32_t glyphs = state->button.usb_selected ? 0x5e064c00 : 0x48396f00;
    for (unsigned row = 0; row < 5; ++row)
        state->display[row * 2] = glyphs;
    __asm__ volatile("dmb" ::: "memory");
    state->display_until = tick + 2800;
    U32(DISPLAY_PTR) = (uintptr_t)state->display;
}

#endif
void duplex_service(void)
{
    initialize_once();
    uint32_t tick = U32(TIMER_TICK);
    // The factory panel event decoder at 0x9fc6 updates this held mask.
    // The separate snapshot read by the boot chord never changes in play.
#ifdef DUAL_DECK
    boot_effects();
#else
    uint32_t keys = U32(PANEL_KEYS);
    if (source_button(&state->button, (keys & SOURCE_MODE_KEY) != 0, tick))
        show_source(tick);
#endif
    if (U32(DISPLAY_PTR) == (uintptr_t)state->display && (int32_t)(tick - state->display_until) >= 0)
        U32(DISPLAY_PTR) = state->previous_display;

    tempo_expire(&state->clock, tick);
#ifdef BEAT_PANEL
    service_beat(tick);
#ifdef SIX_TEST
    STOCK_FN(void (*)(void),0xe165)();
#endif
#endif
    uint16_t bpm = state->clock.bpm100;
    if (state->clock.have_tick && bpm && (bpm != state->previous_bpm || bpm != U16(0x20000e94))) {
        if (U8(0x20000e79)) {
            U8(0x20000e79) = 0;
            STOCK_FN(void (*)(unsigned, unsigned), 0x5d67)(0x53, 0);
        }
        state->previous_bpm = bpm;
        U16(0x20000e94) = bpm;
        STOCK_FN(void (*)(unsigned), 0x6c7b)(bpm);
    }
    if (state->clock.phase_pending) {
        state->clock.phase_pending = false;
        if (tick - state->clock.phase_tick <= 32) {
            state->phase_sent = true;
            state->phase_until = tick + 32; // Expire in 8 ms if Tremolo is bypassed.
            STOCK_FN(void (*)(unsigned, unsigned), 0x5d67)(0x78, 0x51);
        }
    } else if (state->phase_sent && (!state->clock.playing || (int32_t)(tick - state->phase_until) >= 0)) {
        state->phase_sent = false;
        STOCK_FN(void (*)(unsigned, unsigned), 0x5d67)(0x78, 0);
    }
}

void duplex_midi_byte(unsigned value)
{
    initialize_once();
#ifdef BEAT_PANEL
    if (state->mode>=2) return;
#endif
    uint8_t packet[4] = {0x0f, (uint8_t)value, 0, 0};
    if (value == 0xf2) {
        state->spp_bytes = 2;
        return;
    }
    if (value < 0x80 && state->spp_bytes) {
        if (state->spp_bytes-- == 2) {
            state->spp_low = value;
            return;
        }
        packet[0] = 3;
        packet[1] = 0xf2;
        packet[2] = state->spp_low;
        packet[3] = value;
    } else if (value < 0xf8) {
        state->spp_bytes = 0;
        return;
    }
#ifdef BEAT_PANEL
    clock_byte(packet);
#else
    tempo_midi(&state->clock, packet, U32(TIMER_TICK));
#endif
}

#ifdef DUAL_DECK
#ifdef SIX_TEST
#include "six/local.inc"
#else
#include "dualdeck/local.inc"
#endif
#else
bool duplex_local(void)
{
    initialize_once();
    bool playback = U8(USB_CONFIGURED) == 1 && U8(PLAYBACK_ALTERNATE) == 2;
    if (!playback) {
        if (state->was_playing)
            playback_reset(&state->playback);
    }
    state->was_playing = playback;
    if (playback && STOCK_FN(unsigned (*)(unsigned), 0xcec5)(1)) {
        const uint8_t *data = STOCK_FN(const uint8_t *(*)(unsigned), 0xcef3)(0);
        unsigned bytes = STOCK_FN(unsigned (*)(void), 0xcee7)();
        playback_packet(&state->playback, data, bytes);
        STOCK_FN(void (*)(void), 0xcf09)();
    }
    uint32_t phase = U32(SESSION + 4);
    bool use_usb = state->button.usb_selected && phase >= 3 && phase < 10 && !U32(SESSION + 52);
    if (!playback && !use_usb)
        return false;
    uint32_t temporary[16];
    uint32_t *buffer = use_usb ? (uint32_t *)(AUDIO_STATE + 0x14c) : temporary;
    playback_block(&state->playback, buffer);
    if (!use_usb)
        return false;
    STOCK_FN(void (*)(void), 0x8101)();
    playback_mark_block((uint32_t *)(AUDIO_STATE + 0x18c));
    return true;
}

#endif
void duplex_feedback(void)
{
    initialize_once();
    uint32_t level = playback_feedback(&state->playback);
    STOCK_FN(void (*)(unsigned, const void *, unsigned), 0x894d)(2, &level, 3);
}

// Return true for invalid interface requests so the adapter can stall EP0.
// The original dispatcher and endpoint setup still handle accepted requests.
bool duplex_route_setup(void)
{
    uint8_t type = U8(USB_SETUP), request = U8(USB_SETUP+1);
    if (type & 0x60 || (request != 10 && request != 11))
        return false;
    unsigned interface = U16(USB_SETUP+4), value = U16(USB_SETUP+2), length = U16(USB_SETUP+6);
    if (U8(USB_CONFIGURED) != 1 || interface > 4)
        return true;
    bool audio = interface == 1 || interface == 2;
    if (request == 10)
        return type != 0x81 || value != 0 || length != 1;
    if (type != 1 || length || value > audio)
        return true;
    if (audio) {
        unsigned original = 3 - interface;
        if (value && U8(USB_CONFIGURED + 0xe + original) != 2)
            ++U32(SESSION+0x58);
        U16(USB_SETUP+4) = original;
        U16(USB_SETUP+2) = value * 2;
    } else {
        U16(USB_SETUP+4) = 0; // Stock alternate zero has no USB side effects.
    }
    return false;
}

void duplex_get_alt(uint8_t *answer)
{
    unsigned interface = U16(USB_SETUP+4);
    if (interface == 1)
        *answer = U8(CAPTURE_ALTERNATE) >> 1;
    else if (interface == 2)
        *answer = U8(PLAYBACK_ALTERNATE) >> 1;
}
