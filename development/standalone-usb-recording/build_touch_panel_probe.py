"""Build a stock 1.06 Controller-only touch panel diagnostic VSB."""

import argparse
from hashlib import sha256
from pathlib import Path
from struct import iter_unpack, pack

from check_recording import HERE, VSB_SHA, assemble
from firmware_layout import (
    APP_ADDRESS, DELTA, TABLE_COPY, TABLE_COPY_RESUME, TABLE_END, TABLE_RELOCATED,
    table_delta, thumb_branch,
)

STOCK = HERE.parent / "official/KaossDJ_v0106.vsb"
PANEL_RAM = 0x20004FC0   # In the stock application's previously audited diagnostic space.
HOOKS = (
    (0x9DF8, 0x00, thumb_branch(0x9DF8, 0xC4D0, link=True), True),
    (0xA238, 0x10, bytes.fromhex("04 f1 20 01"), False),
    (0xA214, 0x44, thumb_branch(0xA214, 0xC6A2, link=True), True),
    (0x8E36, 0xC8, thumb_branch(0x8E36, 0xAE40), False),
)


def build(stock_vsb):
    if sha256(stock_vsb).hexdigest() != VSB_SHA:
        raise ValueError("触摸面板诊断以原厂 1.06 为基线")
    stock = stock_vsb[256:]
    decoder = assemble("restore_control_table.S",
                       ("COMPACT_XOR_LAYOUT", f"COMPACT_DELTA_ADDRESS={DELTA:#x}"))
    delta = table_delta(stock, compact_xor=True)
    entry = (DELTA + len(delta) + 3) & ~3
    probe = assemble("touch_panel_probe.S", (f"PANEL_CODE={entry:#x}", f"PANEL_RAM={PANEL_RAM:#x}"))
    assert TABLE_RELOCATED + len(decoder) <= DELTA
    assert entry + len(probe) <= TABLE_END, (hex(entry), len(probe), hex(TABLE_END))
    image = bytearray(stock)

    def put(address, blob):
        start = address - APP_ADDRESS
        assert 0 <= start <= len(image) - len(blob)
        image[start:start + len(blob)] = blob

    put(TABLE_RELOCATED, decoder)
    put(DELTA, delta)
    put(entry, probe)
    put(TABLE_COPY, pack("<H", 0x4640) + thumb_branch(TABLE_COPY + 2, TABLE_RELOCATED, link=True)
        + thumb_branch(TABLE_COPY + 6, TABLE_COPY_RESUME))
    for address, offset, original, link in HOOKS:
        index = address - APP_ADDRESS
        assert stock[index:index + 4] == original, hex(address)
        put(address, thumb_branch(address, entry + offset, link=link))
    put(0x500E, bytes(2))
    put(0x500E, pack("<H", -sum(i for i, in iter_unpack("<H", image)) & 0xFFFF))
    ipl = 0xC800 - APP_ADDRESS
    assert image[ipl:ipl + 0x400] == stock[ipl:ipl + 0x400]
    assert sum(i for i, in iter_unpack("<H", image)) & 0xFFFF == 0
    return stock_vsb[:256] + image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    data = build(STOCK.read_bytes())
    with args.output.open("xb") as file:
        file.write(data)
    print(sha256(data).hexdigest(), args.output)


if __name__ == "__main__":
    main()
