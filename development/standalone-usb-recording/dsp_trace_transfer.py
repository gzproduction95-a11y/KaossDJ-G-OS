"""Reassemble a frozen DSP trace from a local recording of the experimental SysEx messages."""

import argparse
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path
from struct import unpack_from
from zlib import crc32

from check_dsp_return_alignment import MAX_DELAY, Undetermined, identify_alignment, identify_single_input
from dsp_trace_capture import DESCRIPTOR, FRAME, decode_capture

PREFIX = bytes.fromhex("f0 42 21 78 7f 72 7f")
TYPE = bytes.fromhex("4b 44 01 01")
SUFFIX = bytes.fromhex("00 f7")
MAX_RAW = 14
MAX_TOTAL = (1 << 21) - 1


def number7(fields):
    return sum(value << (7 * index) for index, value in enumerate(fields))


@dataclass(frozen=True)
class Fragment:
    session: int
    offset: int
    total: int
    data: bytes


def parse_message(message):
    """Ignore unrelated MIDI. Reject malformed frames that claim our exact type."""
    if not message.startswith(PREFIX + TYPE):
        return None
    if not message.endswith(SUFFIX):
        raise ValueError("truncated trace message")
    body = message[len(PREFIX):-len(SUFFIX)]
    if len(body) < 16 or any(value >= 128 for value in body) or sum(body) % 128:
        raise ValueError("invalid trace data or check7")
    session = number7(body[4:6])
    offset = number7(body[6:9])
    total = number7(body[9:12])
    count = body[12]
    if not 1 <= count <= MAX_RAW or offset + count > total:
        raise ValueError("invalid trace fragment range")
    packed = body[13:-1]
    if len(packed) != count + (count + 6) // 7:
        raise ValueError("incorrect packed length")
    cursor = 0
    data = bytearray()
    while len(data) < count:
        n = min(7, count - len(data))
        mask = packed[cursor]
        if mask >> n:
            raise ValueError("unused mask bits are set")
        data.extend((packed[cursor + i + 1] | ((mask >> i & 1) << 7)) for i in range(n))
        cursor += n + 1
    return Fragment(session, offset, total, bytes(data))


class FrozenTrace:
    def __init__(self, session, total):
        if not 0 <= session < (1 << 14) or not DESCRIPTOR.size + FRAME.size * 4 + 4 <= total <= MAX_TOTAL:
            raise ValueError("invalid session or total")
        if (total - DESCRIPTOR.size - 4) % (FRAME.size * 4):
            raise ValueError("trace is not an integral number of four-frame blocks")
        self.session = session
        self.total = total
        self.buffer = bytearray(total)
        self.received = bytearray(total)

    def add(self, fragment):
        if fragment.session != self.session or fragment.total != self.total:
            raise ValueError("capture identity or size changed")
        begin = fragment.offset
        end = begin + len(fragment.data)
        if not fragment.data or begin < 0 or end > self.total:
            raise ValueError("fragment outside capture")
        for i, value in enumerate(fragment.data, begin):
            if self.received[i] and self.buffer[i] != value:
                raise ValueError("conflict with an earlier fragment")
        self.buffer[begin:end] = fragment.data
        self.received[begin:end] = bytes([1]) * len(fragment.data)

    def finish(self):
        gap = self.received.find(0)
        if gap >= 0:
            raise ValueError(f"incomplete capture, first missing byte {gap}")
        view = memoryview(self.buffer)
        expected, = unpack_from("<I", view, self.total - 4)
        if crc32(view[:-4]) != expected:
            raise ValueError("end-to-end CRC32 mismatch")
        return bytes(view[:DESCRIPTOR.size]), bytes(view[DESCRIPTOR.size:-4])


def sysex_messages(wire):
    message = bytearray()
    for byte in wire:
        if byte >= 0xf8:  # Real-time MIDI bytes can interrupt a SysEx message.
            continue
        if byte == 0xf0:
            if message.startswith(PREFIX + TYPE):
                raise ValueError("new SysEx before end of trace message")
            message = bytearray([byte])
        elif message:
            if byte == 0xf7:
                message.append(byte)
                yield bytes(message)
                message.clear()
            elif byte & 0x80 or len(message) >= 64:
                if message.startswith(PREFIX + TYPE):
                    raise ValueError("interrupted or oversized trace message")
                message.clear()
            else:
                message.append(byte)
    if message.startswith(PREFIX + TYPE):
        raise ValueError("truncated trace message at end of input")


def recover(wire, session, *, master_trace=False):
    capture = None
    for message in sysex_messages(wire):
        fragment = parse_message(message)
        if fragment is None or fragment.session != session:
            continue
        if capture is None:
            capture = FrozenTrace(session, fragment.total)
        capture.add(fragment)
    if capture is None:
        raise ValueError("selected capture session was not present")
    descriptor, payload = capture.finish()
    return decode_capture(descriptor, payload, master_trace=master_trace), sha256(payload).hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wire", type=Path, help="a local raw MIDI byte stream")
    parser.add_argument("--session", type=int, required=True, help="14-bit capture ID for this connection")
    parser.add_argument("--single-input", action="store_true")
    args = parser.parse_args()
    try:
        (adc, returned), digest = recover(args.wire.read_bytes(), args.session)
        if args.single_input:
            matches = identify_single_input(adc, returned)
        else:
            matches = dict(enumerate(identify_alignment(adc, returned, MAX_DELAY)))
        print(json.dumps({"frames": len(adc), "sha256": digest,
                          "returns": [dict(return_lane=i, **asdict(m)) for i, m in matches.items()]}))
    except Undetermined as error:
        parser.exit(2, f"undetermined: {error}\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"invalid capture: {error}\n")
