"""Compare recorded 1 ms phase profiles with packet-local sample-rate mismatch."""

import argparse
import cmath
import math
from pathlib import Path
from statistics import median

from analyze_capture import FREQUENCIES, measure, periodic_timing, read_pcm

FRAME_HZ = 1000
HARMONICS = range(-8, 9)
PHASE_POINTS = 64


def packet_prefixes(source_rate, nominal_rate=44100, seconds=4):
    """Model a consumer selecting the 44/45-sample prefix of each source millisecond."""
    per_second = [sum(math.sin(math.tau * tone * index / source_rate) for tone in FREQUENCIES)
                  for index in range(source_rate)]
    output = []
    for frame in range(FRAME_HZ):
        start = frame * source_rate // FRAME_HZ
        count = (frame + 1) * nominal_rate // FRAME_HZ - frame * nominal_rate // FRAME_HZ
        output.extend(per_second[start:start + count])
    return output * seconds


def phase_profile(samples, rate, tone):
    frequencies = [tone + k * FRAME_HZ for k in HARMONICS]
    basis = [tuple(cmath.exp(-1j * math.tau * hz * i / rate) for i in range(rate))
             for hz in frequencies]
    inverse = [tuple(cmath.exp(1j * math.tau * k * i / PHASE_POINTS) for k in HARMONICS)
               for i in range(PHASE_POINTS)]
    profiles = []
    for start in range(0, len(samples) - rate + 1, rate):
        block = samples[start:start + rate]
        power = sum(value ** 2 for value in block) / rate
        if not power:
            continue
        coeff = [sum(value * phasor for value, phasor in zip(block, ref)) / rate for ref in basis]
        carrier = coeff[-HARMONICS.start]
        if 2 * abs(carrier) ** 2 < 0.15 * power:
            continue
        envelope = [sum(value * phasor for value, phasor in zip(coeff, weights)) / carrier
                    for weights in inverse]
        profiles.append([cmath.phase(value) * rate / (math.tau * tone) for value in envelope])
    if not profiles:
        raise ValueError("No one-second interval with a strong probe tone")
    return [median(values) for values in zip(*profiles)]


def centered(values):
    average = sum(values) / len(values)
    return [value - average for value in values]


def best_cyclic_fit(actual, model):
    """Align unknown packet phase, but keep absolute amplitude to distinguish rates."""
    actual, model = centered(actual), centered(model)
    squared_error = min(sum((a - b) ** 2 for a, b in zip(actual, model[i:] + model[:i]))
                        for i in range(len(model)))
    return math.sqrt(squared_error / len(actual))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("standalone_recording", type=Path)
    parser.add_argument("controller_recording", type=Path)
    args = parser.parse_args()
    rate, _, standalone = read_pcm(args.standalone_recording)
    control_rate, _, controller = read_pcm(args.controller_recording)
    if rate != 44100 or control_rate != rate:
        raise ValueError("This comparison expects two 44.1 kHz probe recordings")
    tone = FREQUENCIES[-1]
    actual = phase_profile(standalone[0], rate, tone)
    control = phase_profile(controller[0], rate, tone)
    for name, signal, profile in (("Standalone", standalone[0], actual),
                                  ("Controller", controller[0], control)):
        timing = periodic_timing(signal, rate)
        print(name, "periodic phase range", round(max(profile) - min(profile), 3), "samples;",
              "1 kHz components", tuple(round(number, 3) for number in timing[:2]))
    for native in (44100, 46000, 47000, 48000, 49000):
        signal = packet_prefixes(native)
        model = phase_profile(signal, rate, tone)
        timing = periodic_timing(signal, rate)
        print(f"{native} to {rate} Hz: timing {tuple(round(number, 3) for number in timing[:2])}, "
              f"residual {measure(signal, rate)[1]:.2f} dB, "
              f"Standalone phase RMS mismatch {best_cyclic_fit(actual, model):.3f} samples")


if __name__ == "__main__":
    main()
