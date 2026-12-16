"""Prepare a stereo calibration signal or identify physical jacks from two locally saved takes."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import random
from struct import pack
import wave

from check_dsp_return_alignment import Undetermined, identify_single_input
from dsp_trace_transfer import recover

RATE = 48_000


def stimulus(frames):
    """Independent, gently filtered noise per channel, peak below -18 dBFS."""
    rng = random.Random(9506331)
    previous = (0, 0)
    for i in range(frames):
        noise = (rng.randint(-4000, 4000), rng.randint(-4000, 4000))
        fade = min(240, i, frames - 1 - i)
        yield tuple((a + b) * fade // 480 for a, b in zip(previous, noise))
        previous = noise


def match_decks(a, b):
    """Arguments are synchronous observations labelled by the one physical jack connected for each take."""
    matched = {}
    used_adc, used_return = set(), set()
    for name, (adc, returned) in (("A", a), ("B", b)):
        matches = identify_single_input(adc, returned)
        lanes = set(matches)
        sources = {match.source for match in matches.values()}
        if used_return & lanes or used_adc & sources:
            raise Undetermined("the two observations select overlapping physical signal paths")
        used_return.update(lanes)
        used_adc.update(sources)
        matched[name] = [dict(return_lane=lane, **asdict(match)) for lane, match in matches.items()]
    return matched


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="action", required=True)
    create = modes.add_parser("tone", help="create a new, four-second stereo 48 kHz WAV")
    create.add_argument("wav", type=Path)
    match = modes.add_parser("match", help="each positional recording is labelled by its connected jack")
    match.add_argument("a", type=Path, help="local raw trace with a stereo source connected only to Deck A")
    match.add_argument("b", type=Path, help="local raw trace with a stereo source connected only to Deck B")
    match.add_argument("--a-session", required=True, type=int)
    match.add_argument("--b-session", required=True, type=int)
    args = parser.parse_args()
    try:
        if args.action == "tone":
            pcm = b"".join(pack("<2h", *pair) for pair in stimulus(4 * RATE))
            with args.wav.open("xb") as out, wave.open(out, "wb") as wav:
                wav.setparams((2, 2, RATE, 0, "NONE", "not compressed"))
                wav.writeframes(pcm)
        else:
            a, a_sha = recover(args.a.read_bytes(), args.a_session)
            b, b_sha = recover(args.b.read_bytes(), args.b_session)
            result = match_decks(a, b)
            print(json.dumps({"jack_mapping": result, "pcm_sha256": {"A": a_sha, "B": b_sha}}, indent=2))
    except Undetermined as error:
        parser.exit(2, f"undetermined: {error}\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"invalid input: {error}\n")


if __name__ == "__main__":
    main()
