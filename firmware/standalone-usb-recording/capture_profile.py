"""Derive a candidate capture-only UAC1 configuration from stock 1.06 descriptors."""
from struct import pack

CONFIG_ADDRESS = 0xf6b0
APP_ADDRESS = 0x5000
HOST_RECORD_INTERFACE = 1
FACTORY_RECORD_INTERFACE = 2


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
