"""Derive a candidate capture-only UAC1 configuration from stock 1.06 descriptors."""
from struct import pack

CONFIG_ADDRESS = 0xf6b0
APP_ADDRESS = 0x5000
HOST_RECORD_INTERFACE = 1
FACTORY_RECORD_INTERFACE = 2
HOST_PLAYBACK_INTERFACE = 2
FACTORY_PLAYBACK_INTERFACE = 1
MIDI_CONTROL_INTERFACE = 3
MIDI_STREAM_INTERFACE = 4


def descriptors(blob):
    cursor = 0
    while cursor < len(blob):
        size = blob[cursor]
        if size < 2 or size > len(blob) - cursor:
            raise ValueError("Malformed USB descriptor length")
        yield blob[cursor:cursor + size]
        cursor += size


def capture_configuration(firmware, *, stock_alternate=1):
    if stock_alternate not in (1, 2):
        raise ValueError("Expected factory 44.1 or 48 kHz capture alternate")
    start = CONFIG_ADDRESS - APP_ADDRESS
    end = start + int.from_bytes(firmware[start + 2:start + 4], "little")
    original = list(descriptors(firmware[start:end]))
    configuration = bytearray(original[0])
    control_interface = original[1]
    terminals = [item for item in original[3:7] if item[3] in (3, 4)]
    ac_header = pack("<BBBHHBB", 9, 0x24, 1, 0x0100,
                     9 + sum(map(len, terminals)), 1, HOST_RECORD_INTERFACE)

    recording = []
    keep = False
    for item in original[7:]:
        if item[1] == 4:
            interface, alternate = item[2:4]
            if recording and (interface != FACTORY_RECORD_INTERFACE or alternate > stock_alternate):
                break
            keep = interface == FACTORY_RECORD_INTERFACE and alternate in (0, stock_alternate)
            if not keep:
                continue
            item = item[:2] + bytes([HOST_RECORD_INTERFACE, int(alternate != 0)]) + item[4:]
        if keep:
            recording.append(item)

    body = b"".join([control_interface, ac_header, *terminals, *recording])
    configuration[2:4] = pack("<H", len(configuration) + len(body))
    configuration[4] = 2
    return bytes(configuration) + body


def record_alternate(request):
    """Map a standard SET_INTERFACE request in this candidate to the stock firmware."""
    if len(request) != 8 or request[:2] != b"\x01\x0b":
        return None
    if request[2:4] not in (b"\0\0", b"\1\0") or request[4:] != bytes([HOST_RECORD_INTERFACE, 0, 0, 0]):
        return None
    return request[:4] + bytes([FACTORY_RECORD_INTERFACE, 0, 0, 0])


def duplex_configuration(firmware):
    """Stereo 48 kHz in and out, with the native bidirectional MIDI endpoints."""
    start = CONFIG_ADDRESS - APP_ADDRESS
    size = int.from_bytes(firmware[start + 2:start + 4], "little")
    original = list(descriptors(firmware[start:start + size]))
    capture = list(descriptors(capture_configuration(firmware, stock_alternate=2)))

    # Keep the factory AudioControl topology and make the USB playback
    # terminal a stereo pair. The capture terminal already describes stereo.
    configuration = bytearray(original[0])
    header = original[2][:-2] + bytes([HOST_PLAYBACK_INTERFACE, HOST_RECORD_INTERFACE])
    terminals = list(original[3:7])
    terminals[0] = terminals[0][:7] + bytes([2, 3, 0]) + terminals[0][10:]

    playback, midi = [], []
    interface = alternate = None
    for item in original[7:]:
        if item[1] == 4:
            interface, alternate = item[2:4]
        if interface in (MIDI_CONTROL_INTERFACE, MIDI_STREAM_INTERFACE):
            midi.append(item)
        elif interface == FACTORY_PLAYBACK_INTERFACE and alternate in (0, 2):
            if item[1] == 4:
                item = item[:2] + bytes([HOST_PLAYBACK_INTERFACE, alternate // 2]) + item[4:]
            elif item[1:3] == b"\x24\x02":
                item = item[:4] + b"\x02" + item[5:]
            elif item[1:3] == b"\x05\x01":
                item = item[:4] + pack("<H", 49 * 2 * 3) + item[6:]
            playback.append(item)

    body = b"".join([original[1], header, *terminals, *capture[5:], *playback, *midi])
    # Capture starts after config, control interface/header and two terminals.
    assert capture[5][1:4] == bytes([4, HOST_RECORD_INTERFACE, 0])
    configuration[2:4] = pack("<H", len(configuration) + len(body))
    configuration[4] = MIDI_STREAM_INTERFACE + 1
    return bytes(configuration) + body
