"""Replay the factory sender under two hypothetical erase policies. No device transport."""

import argparse
from hashlib import sha256
from pathlib import Path

from legacy_encoder_probe import legacy_thin
from legacy_transfer_probe import LegacyTransfer

APP_START = 0x5000
APP_SIZE = 0xb000
PAGE_SIZE = 0x400
PACKET_SIZE = 0x100
IPL_ENTRY_PAGE = 0xc800
STOCK_VSB_SHA = "a15e48a3926e47bcb90dae2f6b2657a8adde3b102c687e0efabbba115156a2e5"


def u7(digits):
    value = 0
    for digit in digits:
        assert digit < 128
        value = (value << 7) | digit
    return value


def decode_packet(frame):
    assert frame[6] == 6  # The captured stock 1.06 image uses ordinary data packets only.
    encoded = frame[11:-2]
    assert sum(encoded) & 127 == frame[-2]
    payload = bytearray()
    for offset in range(0, len(encoded), 8):
        mask = encoded[offset]
        payload.extend(value | ((mask >> bit & 1) << 7)
                       for bit, value in enumerate(encoded[offset + 1:offset + 8]))
    assert len(payload) == PACKET_SIZE
    return u7(frame[7:11]) * PACKET_SIZE, payload


def replay(stock, packets, erase_at_start):
    # Both behaviors can produce the same successful result from the stock transcript.
    blank = b"\xff" * PAGE_SIZE
    flash = bytearray(b"\xff" * len(stock) if erase_at_start else stock)
    if erase_at_start:
        touched = set(range(0, len(stock), PAGE_SIZE))
    else:
        touched = set()
    for offset, payload in packets:
        page = offset // PAGE_SIZE * PAGE_SIZE
        if page not in touched:
            flash[page:page + PAGE_SIZE] = blank
            touched.add(page)
        assert all(old & value == value for old, value in zip(flash[offset:offset + PACKET_SIZE], payload))
        flash[offset:offset + PACKET_SIZE] = payload
    return bytes(flash)


def test(legacy, stock_vsb):
    vsb = stock_vsb.read_bytes()
    assert sha256(vsb).hexdigest() == STOCK_VSB_SHA
    stock = vsb[256:]
    messages = LegacyTransfer(legacy_thin(legacy), vsb, 1, PACKET_SIZE, True, 5).run()
    query_caps, query_version, start, *data_frames = messages
    assert (query_caps[6], query_version[6], start[6]) == (0, 2, 4)
    assert (u7(start[9:13]), u7(start[13:17]), u7(start[19:23])) == (APP_START, APP_SIZE, PACKET_SIZE)
    packets = [decode_packet(frame) for frame in data_frames]
    assert [offset for offset, _ in packets] == list(range(0, APP_SIZE, PACKET_SIZE))
    assert b"".join(payload for _, payload in packets) == stock
    assert replay(stock, packets, erase_at_start=True) == replay(stock, packets, erase_at_start=False) == stock
    print("Both hypothetical receivers reconstruct the same stock image from all 176 factory packets.")

    entry_offset = IPL_ENTRY_PAGE - APP_START
    entry = slice(entry_offset, entry_offset + PAGE_SIZE)
    assert stock[entry] != b"\xff" * PAGE_SIZE
    for packets_to_replay in ([], packets[:1], [
            item for item in packets if item[0] // PAGE_SIZE != entry_offset // PAGE_SIZE]):
        assert replay(stock, packets_to_replay, erase_at_start=True)[entry] == b"\xff" * PAGE_SIZE
        assert replay(stock, packets_to_replay, erase_at_start=False)[entry] == stock[entry]
    print("Models give opposite IPL-page outcomes at BEGIN, after the first packet, and if the IPL packets are omitted.")
    print("Omission replay assumes packets are accepted. The actual IPL parser and its erase policy were not executed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("legacy_updater", type=Path)
    parser.add_argument("stock_vsb", type=Path)
    args = parser.parse_args()
    test(args.legacy_updater, args.stock_vsb)
