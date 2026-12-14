"""Read a frozen Blackfin trace from local files and identify its stereo returns."""

import argparse
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
from struct import Struct

from check_dsp_return_alignment import (
    MAX_DELAY, Undetermined, identify_alignment, identify_single_input,
)

DESCRIPTOR = Struct("<III")  # Tagged pointer, allocated frames, committed frames
FRAME = Struct("<8i")  # Four ADC words, then four profile-specific words
FRAMES_PER_BLOCK = 4


def decode_capture(descriptor, payload, *, frozen_early=False, master_trace=False):
    if len(descriptor) != DESCRIPTOR.size:
        raise ValueError("expected a 12-byte Blackfin trace descriptor")
    address, capacity, committed = DESCRIPTOR.unpack(descriptor)
    if address & 3 != int(master_trace):
        raise ValueError("unexpected DSP trace profile")
    address &= ~3
    if not address or address % 4 or address + capacity * FRAME.size > 2**32:
        raise ValueError("invalid descriptor address range")
    if not committed or committed % FRAMES_PER_BLOCK or committed > capacity:
        raise ValueError("invalid committed frame count")
    if not frozen_early and capacity - committed >= FRAMES_PER_BLOCK:
        raise ValueError("descriptor still has room for another callback block")
    if len(payload) != committed * FRAME.size:
        raise ValueError("payload length differs from committed frame count")
    adc, returned = [], []
    for frame in FRAME.iter_unpack(payload):
        adc.append(tuple(v >> 8 for v in frame[:4]))
        returned.append(tuple(v >> 8 for v in frame[4:]))
    return adc, returned


def analyze(descriptor, payload, single_input, max_delay):
    adc, returned = decode_capture(descriptor, payload)
    if single_input:
        matches = identify_single_input(adc, returned, max_delay)
    else:
        matches = dict(enumerate(identify_alignment(adc, returned, max_delay)))
    return {
        "frames": len(adc), "sha256": sha256(payload).hexdigest(),
        "returns": [dict(return_lane=lane, **asdict(match)) for lane, match in matches.items()],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("descriptor", type=Path, help="the final 12-byte descriptor")
    parser.add_argument("payload", type=Path, help="exactly the committed samples, with no unused tail")
    parser.add_argument("--single-input", action="store_true", help="one connected stereo input")
    parser.add_argument("--max-delay", type=int, default=MAX_DELAY)
    args = parser.parse_args()
    try:
        result = analyze(args.descriptor.read_bytes(), args.payload.read_bytes(),
                         args.single_input, args.max_delay)
    except Undetermined as exc:
        parser.exit(2, f"undetermined: {exc}\n")
    except (OSError, ValueError) as exc:
        parser.exit(1, f"invalid capture: {exc}\n")
    print(json.dumps(result, indent=2))
