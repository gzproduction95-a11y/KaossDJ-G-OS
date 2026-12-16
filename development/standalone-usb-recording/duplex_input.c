#include "duplex_input.h"

enum {
    PANEL_TICKS_PER_SECOND = 4000,
    MAX_AUDIO_PACKET_BYTES = 49 * 6,
    MIN_PERIOD = 32,
    MAX_PERIOD = 520,
    CLOCK_TIMEOUT = 1600,
};

#ifndef DUAL_DECK
void playback_reset(struct Playback *playback)
{
    playback->consumed = playback->produced;
    playback->primed = false;
}

static uint32_t pcm24(const uint8_t *data)
{
    return (uint32_t)data[0] << 8 | (uint32_t)data[1] << 16 | (uint32_t)data[2] << 24;
}

bool playback_packet(struct Playback *playback, const uint8_t *packet, size_t bytes)
{
    if (bytes > MAX_AUDIO_PACKET_BYTES || bytes % 6 != 0)
        return false;
    uint32_t write = playback->produced;
    size_t frames = bytes / 6;
    if (write - playback->consumed + frames > PLAYBACK_RING_FRAMES)
        return false;
    for (size_t i = 0; i < frames; ++i) {
        uint32_t *frame = playback->ring[write++ & (PLAYBACK_RING_FRAMES - 1)];
        frame[0] = pcm24(packet);
        frame[1] = pcm24(packet + 3);
        packet += 6;
    }
    playback->produced = write;
    return true;
}

bool playback_block(struct Playback *playback, uint32_t output[16])
{
    uint32_t read = playback->consumed;
    uint32_t available = playback->produced - read;
    if (available >= PLAYBACK_TARGET_FRAMES)
        playback->primed = true;
    if (available < AUDIO_FRAMES_PER_BLOCK)
        playback->primed = false;

    for (unsigned i = 0; i < AUDIO_FRAMES_PER_BLOCK; ++i) {
        const uint32_t *frame = playback->ring[read & (PLAYBACK_RING_FRAMES - 1)];
        output[i * 4] = playback->primed ? frame[0] : 0;
        output[i * 4 + 1] = playback->primed ? frame[1] : 0;
        read += playback->primed;
    }
    playback->consumed = read;
    return playback->primed;
}

#endif
uint32_t playback_feedback(const struct Playback *playback)
{
    // Full-speed UAC1 feedback is 10.14 samples per USB frame.
    int fill = (int)(playback->produced - playback->consumed);
    int correction = (PLAYBACK_TARGET_FRAMES - fill) * 64;
    if (correction > 4096) correction = 4096;
    if (correction < -4096) correction = -4096;
    return (uint32_t)((48 << 14) + correction);
}

void playback_mark_block(uint32_t output[16])
{
    // Two PCM bits, above the wire padding. A complete marker advances on
    // every frame; a factory gain block repeats the same left sample.
    for (unsigned i = 0; i < AUDIO_FRAMES_PER_BLOCK; ++i) {
        output[i * 4] = (output[i * 4] & ~0x300u) | i << 8;
        output[i * 4 + 1] = (output[i * 4 + 1] & ~0x300u) | (i ^ 3u) << 8;
    }
}

void tempo_expire(struct TempoClock *clock, uint32_t tick)
{
    if (clock->have_tick && tick - clock->last_tick >= CLOCK_TIMEOUT) {
        clock->have_tick = false;
#ifdef BEAT_PANEL
        clock->bpm100 = 0;
        clock->pulse_in_beat = 0;
#endif
        clock->periods = 0;
        clock->period_sum = 0;
        clock->phase_arm = false;
        clock->phase_pending = false;
        clock->playing = false;
    }
}

void tempo_midi(struct TempoClock *clock, const uint8_t packet[4], uint32_t tick)
{
    tempo_expire(clock, tick);
    if (packet[0] == 0x03 && packet[1] == 0xf2 && (packet[2] | packet[3]) < 0x80) {
        unsigned song_position = packet[2] | (unsigned)packet[3] << 7;
        clock->pulse_in_beat = (song_position & 3) * 6;
        return;
    }
    if (packet[0] != 0x0f)
        return;
    switch (packet[1]) {
    case 0xfa: // Start: first following Clock is beat zero.
        clock->pulse_in_beat = 0;
        clock->phase_pending = false;
        clock->phase_arm = true;
        clock->playing = true;
        return;
    case 0xfb:
        clock->phase_arm = true;
        clock->playing = true;
        return;
    case 0xfc:
        clock->playing = false;
        clock->phase_pending = false;
        clock->phase_arm = false;
        return;
    case 0xf8:
        break;
    default:
        return;
    }
    if (clock->have_tick) {
        uint32_t period = tick - clock->last_tick;
        // Reject duplicate pulses without moving the timestamp or the beat.
        if (period < MIN_PERIOD)
            return;
        if (period <= MAX_PERIOD) {
            clock->period_sum += period;
            if (++clock->periods == CLOCK_PULSES_PER_BEAT) {
                clock->bpm100 = (60u * 100u * PANEL_TICKS_PER_SECOND + clock->period_sum / 2) /
                                clock->period_sum;
                clock->periods = 0;
                clock->period_sum = 0;
            }
        } else {
            clock->periods = 0;
            clock->period_sum = 0;
        }
    }
    clock->last_tick = tick;
    clock->have_tick = true;
    if (clock->playing) {
        if (clock->pulse_in_beat == 0 && clock->phase_arm) {
            clock->phase_pending = true;
            clock->phase_tick = tick;
            clock->phase_arm = false;
        }
        if (++clock->pulse_in_beat == CLOCK_PULSES_PER_BEAT)
            clock->pulse_in_beat = 0;
    }
}

#ifndef DUAL_DECK
bool source_button(struct SourceButton *button, bool down, uint32_t tick)
{
    if (!down) {
        button->released_since_boot = true;
        button->held = false;
        button->toggled = false;
        return false;
    }
    if (!button->released_since_boot)
        return false;
    if (!button->held) {
        button->held = true;
        button->pressed_at = tick;
        return false;
    }
    if (button->toggled || tick - button->pressed_at < PANEL_TICKS_PER_SECOND)
        return false;
    button->toggled = true;
    button->usb_selected = !button->usb_selected;
    return true;
}

#endif
