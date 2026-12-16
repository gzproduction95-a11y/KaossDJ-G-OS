#ifndef KAOSS_DUPLEX_INPUT_H
#define KAOSS_DUPLEX_INPUT_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum {
    PLAYBACK_RING_FRAMES = 128,
    PLAYBACK_TARGET_FRAMES = 72,
    AUDIO_FRAMES_PER_BLOCK = 4,
    CLOCK_PULSES_PER_BEAT = 24,
};

struct Playback {
    uint32_t produced, consumed;
    bool primed;
#ifdef DUAL_DECK
    uint32_t ring[PLAYBACK_RING_FRAMES][3];
#else
    uint32_t ring[PLAYBACK_RING_FRAMES][2];
#endif
};

void playback_reset(struct Playback *playback);
bool playback_packet(struct Playback *playback, const uint8_t *packet, size_t bytes);
bool playback_block(struct Playback *playback, uint32_t output[16]);
uint32_t playback_feedback(const struct Playback *playback);
void playback_mark_block(uint32_t output[16]);

struct TempoClock {
    uint32_t last_tick, period_sum, phase_tick;
    uint16_t bpm100;
    uint8_t periods, pulse_in_beat;
    bool have_tick, playing, phase_arm, phase_pending;
};

void tempo_midi(struct TempoClock *clock, const uint8_t packet[4], uint32_t tick);
void tempo_expire(struct TempoClock *clock, uint32_t tick);

struct SourceButton {
    uint32_t pressed_at;
    bool released_since_boot, held, toggled, usb_selected;
};

bool source_button(struct SourceButton *button, bool down, uint32_t tick);

#endif
