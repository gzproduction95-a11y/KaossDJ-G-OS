"""Identify an unmodified audio return from synchronous offline PCM captures."""

import argparse
import json
import random
from dataclasses import asdict, dataclass
from pathlib import Path


CHANNELS = 4  # SPORT0 left/right, SPORT1 left/right, in each raw DSP capture.
WINDOW = 128
MIN_WINDOWS = 4
MAX_DELAY = 64
MIN_RMS = 2048  # counts in signed 24-bit PCM, after removing DC
ERROR_LSB = 4


class Undetermined(ValueError):
    """The capture does not uniquely establish a stable mapping."""


@dataclass(frozen=True)
class Match:
    source: int
    delay_frames: int
    polarity: int


def excited(samples):
    count = len(samples)
    variance_numerator = count * sum(v * v for v in samples) - sum(samples) ** 2
    return variance_numerator >= (count * MIN_RMS) ** 2


def compare(source, returned, return_energy):
    """Fit only a signed scale through the origin. Keep near matches as competitors."""
    if not excited(source):
        return None
    energy = sum(x * x for x in source)
    cross = sum(x * y for x, y in zip(source, returned))
    # A competing match within 1% relative RMS is already too close for this probe.
    if (energy * return_energy - cross * cross) * 10000 > energy * return_energy:
        return None
    exact = all(abs(energy * y - cross * x) <= ERROR_LSB * energy
                for x, y in zip(source, returned))
    return cross, energy, exact


def tracks(frames):
    if any(len(frame) != CHANNELS or
           any(type(v) is not int or not -(1 << 23) <= v < (1 << 23) for v in frame)
           for frame in frames):
        raise ValueError("expected four signed 24-bit integers per frame")
    return list(zip(*frames))


def check_unique_anchor(raw, origin, offset):
    """Reject repeated phrases, including copies farther away than the delay search."""
    anchor = raw[origin][offset:offset + WINDOW]
    energy = sum(v * v for v in anchor)
    for channel, track in enumerate(raw):
        for start in range(len(track) - WINDOW + 1):
            if channel == origin and start == offset:
                continue
            if compare(track[start:start + WINDOW], anchor, energy) is not None:
                raise Undetermined("reference waveform recurs elsewhere in the captured tracks")


def identify_alignment(adc, returned, max_delay=MAX_DELAY):
    """Return one relative source, whole-frame delay and sign per return lane."""
    return identify_lanes(adc, returned, max_delay, tuple(range(CHANNELS)))


def identify_lanes(adc, returned, max_delay, lanes):
    """Match the requested return lanes, keeping all four raw sources as competitors."""
    if not 0 <= max_delay <= WINDOW:
        raise ValueError("max_delay must be between 0 and the window length")
    if len(adc) != len(returned):
        raise ValueError("captures must cover the same synchronous frames")
    if len(adc) < max_delay + MIN_WINDOWS * WINDOW:
        raise Undetermined("insufficient contiguous frames")
    raw = tracks(adc)
    incoming = tracks(returned)
    # Append an overlapping last window when needed so the tail is checked as well.
    starts = list(range(max_delay, len(adc) - WINDOW + 1, WINDOW))
    if starts[-1] != len(adc) - WINDOW:
        starts.append(len(adc) - WINDOW)
    mapping = []
    for lane in lanes:
        received = incoming[lane]
        first = None
        for start in starts:
            samples = received[start:start + WINDOW]
            if not excited(samples):
                raise Undetermined(f"return {lane} lacks signal variation at frame {start}")
            if any(v in (-(1 << 23), (1 << 23) - 1) for v in samples):
                raise Undetermined(f"return {lane} reaches a digital rail")
            energy = sum(v * v for v in samples)
            candidates = []
            for origin, track in enumerate(raw):
                for delay in range(max_delay + 1):
                    segment = track[start - delay:start - delay + WINDOW]
                    fit = compare(segment, samples, energy)
                    if fit is not None:
                        candidates.append((origin, delay, fit))
            if len(candidates) != 1:
                raise Undetermined(f"return {lane} has {len(candidates)} competing matches at frame {start}")
            origin, delay, (cross, norm, exact) = candidates[0]
            if not exact:
                raise Undetermined(f"return {lane} exceeds the sample error limit at frame {start}")
            match = Match(origin, delay, 1 if cross > 0 else -1)
            if first is None:
                first = (match, cross, norm)
                if any(v in (-(1 << 23), (1 << 23) - 1) for v in raw[origin]):
                    raise Undetermined(f"source {origin} reaches a digital rail")
                check_unique_anchor(raw, origin, start - delay)
            if match != first[0]:
                raise Undetermined(f"return {lane} changes source, sign or delay at frame {start}")
            # Independent windows must also agree with the first window's scale.
            segment = raw[origin][start - delay:start - delay + WINDOW]
            if any(abs(first[2] * y - first[1] * x) > ERROR_LSB * first[2]
                   for x, y in zip(segment, samples)):
                raise Undetermined(f"return {lane} changes scale at frame {start}")
        mapping.append(first[0])
    if len({m.source for m in mapping}) != len(lanes):
        raise Undetermined("different return lanes select the same source")
    for left, right in zip(mapping[::2], mapping[1::2]):
        if left.source // 2 != right.source // 2 or left.delay_frames != right.delay_frames:
            raise Undetermined("a stereo pair is split between sources or has unequal channel delay")
    return mapping


def identify_single_input(adc, returned, max_delay=MAX_DELAY):
    """Identify only the active stereo path in a one-input observation."""
    if not 0 <= max_delay <= WINDOW:
        raise ValueError("max_delay must be between 0 and the window length")
    if len(adc) != len(returned):
        raise ValueError("captures must cover the same synchronous frames")
    if len(adc) < max_delay + MIN_WINDOWS * WINDOW:
        raise Undetermined("insufficient contiguous frames")

    def one_pair(frames):
        streams = tracks(frames)
        # Only label an inactive input if BOTH its channels stay below the
        # detector floor for the whole take, including transients and DC.
        quiet = [max(map(abs, stream)) < MIN_RMS for stream in streams]
        if quiet == [True, True, False, False]:
            return (2, 3)
        if quiet == [False, False, True, True]:
            return (0, 1)
        raise Undetermined("expected one active stereo pair and one quiet stereo pair")

    sources = one_pair(adc)
    lanes = one_pair(returned)
    matches = identify_lanes(adc, returned, max_delay, lanes)
    if set(match.source for match in matches) != set(sources):
        raise Undetermined("matched sources differ from the active pair")
    return dict(zip(lanes, matches))


def independent_frames(count):
    rng = random.Random(19553)
    return [[rng.randrange(-1800000, 1800000) for _ in range(CHANNELS)]
            for _ in range(count)]


def self_test():
    count = MAX_DELAY + WINDOW * 5 + 17
    adc = independent_frames(count)
    order = (3, 2, 0, 1)
    delays = (15, 15, 24, 24)
    gains = (-0.75, 0.75, 1.25, 1.25)

    def returned(raw, slip=0, change_gain=False):
        rows = []
        for t in range(count):
            row = []
            for source, delay, gain in zip(order, delays, gains):
                offset = delay + (slip if t >= MAX_DELAY + 3 * WINDOW else 0)
                if change_gain and t >= MAX_DELAY + 2 * WINDOW:
                    gain *= 0.5
                row.append(round(raw[t - offset][source] * gain) if t >= offset else 0)
            rows.append(row)
        return rows

    def reject(label, raw, signal):
        try:
            identify_alignment(raw, signal)
        except Undetermined as exc:
            print(f"PASS {label}: rejected ({exc})")
        else:
            raise AssertionError(f"accepted ambiguous case: {label}")

    expect = [Match(s, d, 1 if g > 0 else -1) for s, d, g in zip(order, delays, gains)]
    signal = returned(adc)
    assert identify_alignment(adc, signal) == expect
    print("PASS independent nonperiodic tracks, deck exchange, L/R exchange, mixed signs, fixed gains and delays")
    edge = [[row[0], row[1], adc[max(0, t - MAX_DELAY)][2], adc[max(0, t - MAX_DELAY)][3]]
            for t, row in enumerate(adc)]
    for t, row in enumerate(edge):
        for ch in range(CHANNELS):
            row[ch] += (t + ch) % 3 - 1
    assert identify_alignment(adc, edge) == [Match(ch, 0 if ch < 2 else MAX_DELAY, 1) for ch in range(4)]
    print("PASS search endpoints 0/64 frames with one-LSB quantization error")
    reject("silence", adc, [[0] * CHANNELS for _ in adc])
    reject("one silent stereo input", adc, [[*row[:2], 0, 0] for row in signal])
    periodic = [adc[i % 16] for i in range(count)]
    reject("short repeating phrase", periodic, returned(periodic))
    longer_period = [adc[i % 97] for i in range(count)]
    reject("period longer than the search horizon", longer_period, returned(longer_period))
    same_decks = [row[:2] + row[:2] for row in adc]
    reject("same music on both decks", same_decks, returned(same_decks))
    mono = [[row[0], row[0], row[2], row[3]] for row in adc]
    reject("one mono source with unknown L/R orientation", mono, returned(mono))
    nearly_equal = [[a, b, a + (i % 19), b - (i % 31)] for i, (a, b, _, _) in enumerate(adc)]
    reject("nearly identical decks", nearly_equal, returned(nearly_equal))
    late_copy = [row[:2] + adc[(i - 95) % count][:2] for i, row in enumerate(adc)]
    reject("same music on different decks with a long shift", late_copy, returned(late_copy))
    reject("one frame timing drift", adc, returned(adc, slip=1))
    reject("gain change between windows", adc, returned(adc, change_gain=True))
    switched = [row[:] for row in signal]
    for t in range(count - 9, count):
        switched[t][0] = -switched[t][0]
    reject("sign change in the partial final window", adc, switched)
    clipped = [row[:] for row in signal]
    clipped[MAX_DELAY + WINDOW][0] = (1 << 23) - 1
    reject("clipped return", adc, clipped)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, help='JSON object with synchronous "adc" and "returned" frame arrays')
    parser.add_argument("--max-delay", type=int, default=MAX_DELAY, help="greatest causal delay to search, in frames")
    args = parser.parse_args()
    if args.capture is None:
        self_test()
    else:
        try:
            capture = json.loads(args.capture.read_text())
            mapping = identify_alignment(capture["adc"], capture["returned"], args.max_delay)
            print(json.dumps([asdict(m) for m in mapping]))
        except Undetermined as error:
            parser.exit(2, f"undetermined: {error}\n")
        except (OSError, KeyError, ValueError, TypeError) as error:
            parser.exit(1, f"invalid capture: {error}\n")
