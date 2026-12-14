"""Generate a line-input probe and analyze phase continuity in PCM WAV recordings."""

import argparse
import cmath
import math
from pathlib import Path
from statistics import median
import wave

FREQUENCIES = (300, 3100)
WINDOWS_PER_SECOND = 100
USB_FRAME_HZ = 1000


def probe_samples(rate, seconds):
    tones = [tuple(math.sin(math.tau * hz * i / rate) for i in range(rate)) for hz in FREQUENCIES]
    return [round(0.2 * 32767 * sum(pair))
            for pair in zip(*(tone * seconds for tone in tones))]


def write_probe(path):
    rate = 44100
    samples = probe_samples(rate, 1) * 8
    data = b"".join(value.to_bytes(2, "little", signed=True) for value in samples)
    with path.open("xb") as output, wave.open(output, "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        wav.writeframes(data)


def read_pcm(path):
    with wave.open(str(path), "rb") as wav:
        width, channels, rate = wav.getsampwidth(), wav.getnchannels(), wav.getframerate()
        if width not in (2, 3, 4):
            raise ValueError("Expected 16-, 24- or 32-bit integer PCM WAV")
        pcm = wav.readframes(wav.getnframes())
    full_scale = 1 << (width * 8 - 1)
    return rate, full_scale, [
        [int.from_bytes(pcm[offset:offset + width], "little", signed=True)
         for offset in range(channel * width, len(pcm), channels * width)]
        for channel in range(channels)
    ]


def measure(samples, rate):
    if rate < 16000 or rate % WINDOWS_PER_SECOND:
        raise ValueError("Expected a sample rate divisible by 100, e.g. 44100 or 48000")
    length = rate // WINDOWS_PER_SECOND
    angular = [math.tau * hz / rate for hz in FREQUENCIES]
    references = [tuple(cmath.exp(-1j * omega * i) for i in range(length)) for omega in angular]
    phasors = []
    errors = []
    for offset in range(0, len(samples) - length + 1, length):
        block = samples[offset:offset + length]
        phases = [sum(sample * coeff for sample, coeff in zip(block, ref)) / length
                  for ref in references]
        phasors.append(phases)
        signal = 2 * sum(abs(phase) ** 2 for phase in phases)
        power = sum(value ** 2 for value in block) / length
        dc = (sum(block) / length) ** 2
        errors.append((max(0, power - signal - dc), signal))
    if not phasors:
        raise ValueError("Recording is too short")

    peak = [max(abs(pair[tone]) for pair in phasors) for tone in range(2)]
    if not all(peak):
        raise ValueError("Missing the two probe tones")
    # Skip silence and other windows where either probe tone is too weak.
    active = [all(abs(value) > threshold / 4 for value, threshold in zip(pair, peak))
              for pair in phasors]
    if sum(active) < WINDOWS_PER_SECOND // 2:
        raise ValueError("Need at least half a second containing both probe tones")
    if not any(all(active[i - 3:i + 1]) for i in range(3, len(active))):
        raise ValueError("No uninterrupted interval contains both probe tones")

    # Windows are 10 ms and contain whole cycles of both test tones. Comparing
    # two separated windows avoids measuring phase on the block with the glitch.
    span = 3
    drift = median(cmath.phase(phasors[i][0] / phasors[i - span][0]) / angular[0]
                   for i in range(span, len(active)) if active[i] and active[i - span])
    events = []
    for i in range(span, len(phasors)):
        if not active[i] or not active[i - span]:
            continue
        low, high = [cmath.phase(after / before)
                     for after, before in zip(phasors[i], phasors[i - span])]
        shift = low / angular[0] - drift
        mismatch = math.remainder(high - low * angular[1] / angular[0], math.tau)
        if abs(shift) < 0.8 or abs(mismatch) > 0.25:
            continue
        if events and i - events[-1][1] <= span:
            start, _, previous = events[-1]
            events[-1] = (start, i, max(shift, previous, key=abs))
        else:
            events.append((i - span, i, shift))

    residual = median(error / signal for (error, signal), good in zip(errors, active) if good)
    return events, 10 * math.log10(max(residual, 1e-20))


def periodic_timing(samples, rate):
    """Estimate the phase component at the USB frame cadence for both tones."""
    frequencies = {abs(tone + offset) for tone in FREQUENCIES
                   for offset in (-USB_FRAME_HZ, 0, USB_FRAME_HZ)}
    basis = {hz: tuple(cmath.exp(-1j * math.tau * hz * i / rate) for i in range(rate))
             for hz in frequencies}
    estimates = []
    for start in range(0, len(samples) - rate + 1, rate):
        block = samples[start:start + rate]
        power = sum(value ** 2 for value in block) / rate
        coeff = {hz: sum(value * phasor for value, phasor in zip(block, reference)) / rate
                 for hz, reference in basis.items()}
        if not power or any(2 * abs(coeff[tone]) ** 2 < 0.1 * power for tone in FREQUENCIES):
            continue
        shifts = []
        for tone in FREQUENCIES:
            lower_hz = tone - USB_FRAME_HZ
            lower = coeff[abs(lower_hz)]
            if lower_hz < 0:
                lower = lower.conjugate()
            carrier = coeff[tone]
            upper = coeff[tone + USB_FRAME_HZ] / carrier
            lower = (lower / carrier).conjugate()
            shifts.append((upper - lower) / (1j * math.tau * tone / rate))
        if all(shifts):
            estimates.append((abs(shifts[0]), abs(shifts[1]),
                              abs(math.degrees(cmath.phase(shifts[1] / shifts[0])))))
    if estimates:
        return tuple(median(values) for values in zip(*estimates))
    return None


def report(path):
    rate, full_scale, channels = read_pcm(path)
    analyzed = False
    for index, samples in enumerate(channels, start=1):
        if not any(samples):
            print(f"Channel {index}: silent")
            continue
        try:
            events, residual = measure(samples, rate)
        except ValueError as error:
            print(f"Channel {index}: {error}")
            continue
        analyzed = True
        clipped = sum(value in (-full_scale, full_scale - 1) for value in samples)
        print(f"Channel {index} at {rate} Hz: {len(events)} phase jumps, "
              f"median non-tone residual {residual:.1f} dB, {clipped} full-scale samples")
        timing = periodic_timing(samples, rate)
        if timing is not None:
            low, high, difference = timing
            print(f"  1 kHz periodic phase component: {low:.2f} and {high:.2f} samples equivalent; "
                  f"phase difference {difference:.1f} degrees")
        for start, end, shift in events[:20]:
            print(f"  {start / 100:.2f}–{(end + 1) / 100:.2f} s: {shift:+.2f} samples equivalent")
    if not analyzed:
        raise SystemExit("No channel could be analyzed")


def self_test():
    for rate in (44100, 48000):
        clean = probe_samples(rate, 4)
        quantized = [round(sample / 256) * 256 for sample in clean]
        skip_at, repeat_at = rate, 2 * rate
        altered = (clean[:skip_at] + clean[skip_at + 4:repeat_at]
                   + clean[repeat_at - 4:repeat_at] + clean[repeat_at:])
        assert not measure(clean, rate)[0]
        events, residual = measure(quantized, rate)
        assert not events and residual > measure(clean, rate)[1] + 20
        events, _ = measure(altered, rate)
        assert len(events) == 2
        assert abs(events[0][2] - 4) < 0.25 and abs(events[1][2] + 4) < 0.25, events
        packet = round(rate / 1000)
        events, _ = measure(clean[:skip_at] + clean[skip_at + packet:], rate)
        assert len(events) == 1 and abs(events[0][2] - packet) < 0.25, events
        modulated = []
        for i in range(rate):
            position = i + 1.2 * math.sin(math.tau * USB_FRAME_HZ * i / rate)
            modulated.append(sum(math.sin(math.tau * tone * position / rate) for tone in FREQUENCIES))
        assert max(periodic_timing(clean[:rate], rate)[:2]) < 0.01
        low, high, difference = periodic_timing(modulated, rate)
        assert abs(low - 1.2) < 0.06 and abs(high - 1.2) < 0.06 and difference < 3
        print(f"{rate} Hz: clean and 8-bit controls had no phase jumps. "
              f"Detected +4, -4, +{packet} samples and 1 kHz periodic timing modulation.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--make-probe", type=Path, metavar="WAV")
    mode.add_argument("--analyze", type=Path, metavar="WAV")
    mode.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.make_probe:
        write_probe(args.make_probe)
    elif args.analyze:
        report(args.analyze)
    else:
        self_test()
