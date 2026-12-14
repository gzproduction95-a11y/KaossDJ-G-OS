"""Exercise host-side recovery and one-input alignment, using a native capture when provided."""

import argparse
from hashlib import sha256
from pathlib import Path
from struct import pack
from unittest import TestCase
from zlib import crc32

from check_dsp_return_alignment import Match, Undetermined, identify_alignment, identify_single_input
from deck_alignment import match_decks, stimulus
from dsp_trace_capture import DESCRIPTOR, FRAME, analyze, decode_capture
from dsp_trace_transfer import PREFIX, SUFFIX, TYPE, FrozenTrace, parse_message, recover


def fixture_message(session, pos, total, data):
    def le7(value, width):
        return bytes((value >> (7 * i)) & 127 for i in range(width))
    body = bytearray(TYPE + le7(session, 2) + le7(pos, 3) + le7(total, 3) + bytes([len(data)]))
    for i in range(0, len(data), 7):
        chunk = data[i:i + 7]
        body.append(sum((v >> 7) << bit for bit, v in enumerate(chunk)))
        body.extend(v & 127 for v in chunk)
    return PREFIX + body + bytes([(-sum(body)) & 127]) + SUFFIX


def check(descriptor, payload):
    case = TestCase()
    adc, returned = decode_capture(descriptor, payload)
    assert len(adc) == 576 and len(returned) == 576
    digest = sha256(payload).hexdigest()
    active = ((2, 3), (0, 1))
    for sources, lanes in (active, active[::-1]):
        a = [[v if ch in sources else 0 for ch, v in enumerate(row)] for row in adc]
        b = [[v if ch in lanes else 0 for ch, v in enumerate(row)] for row in returned]
        mapping = identify_single_input(a, b)
        assert list(mapping) == list(lanes) and {m.source for m in mapping.values()} == set(sources)
        # L/R swaps, reverse polarity and per-pair latency are injected by the native fixture.
        expected = {0: Match(3, 15, -1), 1: Match(2, 15, 1), 2: Match(0, 24, 1), 3: Match(1, 24, 1)}
        assert all(m == expected[k] for k, m in mapping.items())
        # One silent opposite port does not establish its mapping. The full two-deck test must refuse.
        with case.assertRaises(Undetermined):
            identify_alignment(a, b)
        contaminated = [row[:] for row in b]
        contaminated[-1][2 if lanes == (0, 1) else 0] = 4096
        with case.assertRaises(Undetermined):
            identify_single_input(a, contaminated)
    with case.assertRaises(Undetermined):
        identify_single_input(adc, returned)
    tones = list(stimulus(4096))
    takes = []
    for start, at, delay in ((280, 0, 7), (1501, 2, 42)):
        raw = [[0] * 4 for _ in range(576)]
        feedback = [[0] * 4 for _ in raw]
        for i, (source_row, return_row) in enumerate(zip(raw, feedback)):
            source_row[at:at+2] = [v * 256 for v in tones[start + i]]
            l, r = tones[start + i - delay]
            return_row[2-at:4-at] = [r * 128, -l * 128]
        takes.append((raw, feedback))
    physical = match_decks(*takes)
    for name, at, delay in (("A", 0, 7), ("B", 2, 42)):
        assert physical[name] == [
            {"return_lane": 2-at, "source": at+1, "delay_frames": delay, "polarity": 1},
            {"return_lane": 3-at, "source": at, "delay_frames": delay, "polarity": -1}]
    with case.assertRaisesRegex(Undetermined, "overlapping"):
        match_decks(takes[0], takes[0])
    print("Generated stereo WAV signal: two separately labelled jacks verified; repeated jack refused.")
    print("Single connected input: both independent takes identified only their active stereo pair.")

    source = descriptor + payload
    obj = source + pack("<I", crc32(source))
    sid = 129
    frames = [fixture_message(sid, offset, len(obj), obj[offset:offset + 14])
              for offset in range(0, len(obj), 14)]
    other = fixture_message(sid + 1, 0, len(obj), bytes([123]))
    # Out-of-order delivery, duplicate, unrelated message, realtime byte during SysEx.
    wire = other + bytes.fromhex("b6 70 00") + frames[0] + b"".join(frames[::-1])
    wire = wire[:9] + b"\xf8" + wire[9:]
    observed, observed_digest = recover(wire, sid)
    assert observed == (adc, returned) and observed_digest == digest
    assert len(analyze(descriptor, payload, False, 64)["returns"]) == 4
    with case.assertRaisesRegex(ValueError, "missing byte 14"):
        recover(b"".join(frames[:1] + frames[2:]), sid)
    bad = fixture_message(sid, 0, len(obj), bytes([obj[0] ^ 1]))
    with case.assertRaisesRegex(ValueError, "conflict"):
        recover(frames[0] + bad, sid)
    corrupt = bytes([obj[0] ^ 1]) + obj[1:14]
    with case.assertRaisesRegex(ValueError, "CRC32"):
        recover(fixture_message(sid, 0, len(obj), corrupt) + b"".join(frames[1:]), sid)
    wrong_size = fixture_message(sid, 0, len(obj) + 128, obj[:14])
    with case.assertRaisesRegex(ValueError, "identity or size"):
        recover(frames[0] + wrong_size, sid)
    for malformed in (frames[0][:-1], frames[0][:-4] + bytes.fromhex("01 00 f7")):
        with case.assertRaises(ValueError):
            recover(malformed, sid)
    # Positive round-trip for every 1..14-byte length, including all possible high bits.
    for size in range(1, 15):
        data = bytes(255 - i for i in range(size))
        assert parse_message(fixture_message(sid, 1, len(obj), data)).data == data
    for desc in (DESCRIPTOR.pack(0, 576, 576), DESCRIPTOR.pack(0xffffff00, 576, 576),
                 DESCRIPTOR.pack(4, 576, 575), DESCRIPTOR.pack(4, 580, 576)):
        with case.assertRaises(ValueError):
            decode_capture(desc, payload)
    with case.assertRaises(ValueError):
        FrozenTrace(sid, 3)
    with case.assertRaises(ValueError):
        decode_capture(descriptor, payload[:-4])
    print(f"{len(frames)} test fragments: byte-exact recovery of {len(payload)} native capture bytes, {digest}.")
    print("Gap, conflicting duplicate, changed total, CRC/check7 damage, truncation and invalid descriptor rejected.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="output of check_dsp_trace_rx.py --export")
    root = parser.parse_args().directory
    check((root / "simulated-descriptor.bin").read_bytes(), (root / "simulated-payload.bin").read_bytes())
