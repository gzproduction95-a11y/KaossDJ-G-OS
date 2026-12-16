"""Inspect a KAOSS DJ SPI capture locally without altering the input."""

import argparse
import json
from functools import reduce
from hashlib import sha256
from itertools import groupby
from operator import xor
from pathlib import Path
from struct import Struct, iter_unpack

from read_spi_diagnostic import CHUNK_BYTES, RANGE_BYTES

SECTOR_BYTES = 4096
STOCK_VSB = Path(__file__).resolve().parent.parent / "official" / "KaossDJ_v0106.vsb"
STOCK_SHA = "a15e48a3926e47bcb90dae2f6b2657a8adde3b102c687e0efabbba115156a2e5"
BLACKFIN_HEADER = Struct("<4I")
BLACKFIN_FILL = 0x0100
BLACKFIN_IGNORE = 0x1000
BLACKFIN_FIRST = 0x4000
BLACKFIN_FINAL = 0x8000


def factory_word_sum(data):
    return sum(word for (word,) in iter_unpack("<H", data)) & 0xffff


def sector_spans(data):
    sectors = (data[offset:offset + SECTOR_BYTES] for offset in range(0, len(data), SECTOR_BYTES))
    blank_zero = bytes(SECTOR_BYTES)
    blank_ff = b"\xff" * SECTOR_BYTES

    def kind(sector):
        if sector == blank_zero:
            return "all_00"
        if sector == blank_ff:
            return "all_ff"
        return "nonuniform_or_other"

    offset = 0
    for label, group in groupby(sectors, key=kind):
        end = offset + sum(1 for _ in group) * SECTOR_BYTES
        yield {"start": offset, "end_exclusive": end, "sectors": label}
        offset = end


def repeat_period(data):
    powers_of_two = {1 << power for power in range(len(data).bit_length() - 1)}
    for size in sorted(powers_of_two | {CHUNK_BYTES}):
        if data[:-size] == data[size:]:
            return size
    return None


def c55x_boot_candidate(data, offset, byte_order):
    # TI SPRA911C §2.6. Conservative detection of complete, even-aligned tables.
    pair = Struct(byte_order + "II")
    entry, register_count = pair.unpack_from(data, offset)
    if not 0x120 <= entry < (1 << 24) or register_count > 64:
        return None
    cursor = offset + pair.size + register_count * 4
    sections = []
    while cursor + 4 <= len(data):
        count = int.from_bytes(data[cursor:cursor + 4], "big" if byte_order == ">" else "little")
        if count == 0:
            if any(s["destination"] <= entry < s["destination"] + s["length"] for s in sections):
                return {"offset": offset, "end_exclusive": cursor + 4, "entry": entry,
                        "byte_order": "big" if byte_order == ">" else "little", "sections": sections}
            return None
        if cursor + pair.size > len(data) or count < 2 or count % 2:
            return None
        _, destination = pair.unpack_from(data, cursor)
        payload = cursor + pair.size
        if destination < 0x120 or destination % 2 or destination + count > (1 << 24):
            return None
        if payload + count > len(data):
            return None
        if any(destination < s["destination"] + s["length"]
               and s["destination"] < destination + count for s in sections):
            return None
        sections.append({"offset": payload, "destination": destination, "length": count})
        cursor = payload + count
    return None


def blackfin_boot_candidate(data, offset):
    """Check a complete ADI 16-byte-header boot stream, including header checksums."""
    cursor = offset
    entries = []
    blocks = 0
    loaded_blocks = 0
    entry_has_data = False
    while cursor + BLACKFIN_HEADER.size <= len(data):
        code, target, length, _argument = BLACKFIN_HEADER.unpack_from(data, cursor)
        payload = cursor + BLACKFIN_HEADER.size
        if code >> 24 != 0xad or reduce(xor, data[cursor:payload]) != 0:
            return None
        if not blocks and not code & BLACKFIN_FIRST:
            return None
        if code & BLACKFIN_FIRST:
            if entries and not entry_has_data:
                return None
            entries.append({"header_offset": cursor, "address": target})
            entry_has_data = False
        end = payload if code & BLACKFIN_FILL else payload + length
        if end > len(data) or target + length > 1 << 32:
            return None
        blocks += 1
        if length and not code & (BLACKFIN_FILL | BLACKFIN_IGNORE):
            loaded_blocks += 1
            entry_has_data |= target <= entries[-1]["address"] < target + length
        if code & BLACKFIN_FINAL:
            if entry_has_data and loaded_blocks:
                return {"offset": offset, "end_exclusive": end, "header_count": blocks,
                        "loaded_block_count": loaded_blocks, "entries": entries}
            return None
        cursor = end
    return None


def blackfin_boot_streams(data):
    candidates = []
    position = data.find(b"\xad", 3)
    while position >= 0:
        offset = position - 3
        stream = None
        if data[position - 2] & (BLACKFIN_FIRST >> 8):
            stream = blackfin_boot_candidate(data, offset)
        if stream is not None:
            candidates.append(stream)
            position = data.find(b"\xad", stream["end_exclusive"] + 3)
        else:
            position = data.find(b"\xad", position + 1)
    return candidates


def inspect(data, stock_vsb):
    if len(data) != RANGE_BYTES:
        raise ValueError(f"预期 {RANGE_BYTES} 字节，实际得到 {len(data)} 字节")
    if sha256(stock_vsb).hexdigest() != STOCK_SHA:
        raise ValueError("用于比对的文件必须是原厂 KAOSS DJ 1.06 VSB")
    spans = list(sector_spans(data))
    stock_matches = {}
    for label, sample in (("stock_1_06_container", stock_vsb),
                          ("stock_1_06_application", stock_vsb[256:])):
        cursor = data.find(sample)
        if cursor >= 0:
            stock_matches[label] = cursor

    candidates = []
    for span in spans:
        if span["sectors"] != "nonuniform_or_other":
            continue
        for offset in range(span["start"], span["end_exclusive"], SECTOR_BYTES):
            for byte_order in (">", "<"):
                table = c55x_boot_candidate(data, offset, byte_order)
                if table is not None:
                    candidates.append(table)
    checksum = factory_word_sum(data)
    return {
        "bytes": len(data),
        "sha256": sha256(data).hexdigest(),
        "factory_little_endian_word_sum": f"0x{checksum:04x}",
        "factory_checksum_passes": checksum == 0,
        "repeat_period_bytes": repeat_period(data),
        "sector_spans": spans,
        "exact_stock_matches": stock_matches,
        "c55x_compatible_layout_candidates": candidates,
        "blackfin_16_byte_header_streams": blackfin_boot_streams(data),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dump", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(inspect(args.dump.read_bytes(), STOCK_VSB.read_bytes()), indent=2))
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
