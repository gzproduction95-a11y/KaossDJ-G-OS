"""Check a size-preserving Blackfin load record transformation, entirely in memory."""

import argparse
from functools import reduce
from hashlib import sha256
from operator import xor
from pathlib import Path
from tempfile import TemporaryDirectory

from check_dsp_mix import DUMP, DUMP_SHA
from check_dsp_trace_rx import SOURCE, assemble
from extract_dsp_region import extract_region
from inspect_spi_dump import (
    BLACKFIN_FILL, BLACKFIN_FINAL, BLACKFIN_HEADER, BLACKFIN_IGNORE,
    blackfin_boot_candidate, factory_word_sum,
)

RECORD = 0x7408c
ORIGINAL_DEST = 0xff901540
TEST_DEST = 0xe7ff00  # Heap 3 in the stock program; loader model only.


def header(flags, destination, length, argument=0):
    original = BLACKFIN_HEADER.pack(0xad000000 | flags, destination, length, argument)
    checksum_byte = reduce(xor, original)
    return original[:2] + bytes([checksum_byte]) + original[3:]


def loaded_ranges(image):
    stream = blackfin_boot_candidate(image, 0)
    assert stream and len(stream["entries"]) == 2
    p = stream["entries"][1]["header_offset"]
    ranges = []
    while True:
        flags, target, length, _ = BLACKFIN_HEADER.unpack_from(image, p)
        if length and not flags & BLACKFIN_IGNORE:
            ranges.append((target, target + length))
        if flags & BLACKFIN_FINAL:
            break
        p += 16 + (0 if flags & BLACKFIN_FILL else length)
    combined = []
    for low, high in sorted(ranges):
        if combined and low <= combined[-1][1]:
            combined[-1] = combined[-1][0], max(high, combined[-1][1])
        else:
            combined.append((low, high))
    return stream, combined


def check(assembler, objcopy):
    image = DUMP.read_bytes()
    assert sha256(image).hexdigest() == DUMP_SHA
    code, dest, size, argument = BLACKFIN_HEADER.unpack_from(image, RECORD)
    assert (code & 65535, dest, size, argument) == (1, ORIGINAL_DEST, 212, 0)
    end = RECORD + 16 + size
    original = image[RECORD + 16:end]
    assert original[:208] == b"\xff" * 208
    with TemporaryDirectory() as tmp:
        routine = assemble(SOURCE, assembler, objcopy, Path(tmp))
    assert len(routine) == 92
    # A real load record for the sampler and a zeroed reserved tail. No branch
    # or heap change is installed. This test image is never written to disk.
    sample_region = routine.ljust(176, b"\0")
    replacement = b"".join([
        header(1 | BLACKFIN_FILL, dest, 208, 0xffffffff),
        header(1, dest + 208, 4), original[208:],
        header(1, TEST_DEST, len(sample_region)), sample_region,
    ])
    assert len(replacement) == end - RECORD and RECORD // 4096 == (end - 1) // 4096
    trial = image[:RECORD] + replacement + image[end:]
    old_stream, old_ranges = loaded_ranges(image)
    new_stream, new_ranges = loaded_ranges(trial)
    assert old_stream["entries"] == new_stream["entries"] and old_stream["end_exclusive"] == new_stream["end_exclusive"]
    assert new_stream["header_count"] == old_stream["header_count"] + 2
    # The added interval is separate from all stock loader writes. This alone
    # does not reserve it against the runtime allocator.
    assert new_ranges == sorted(old_ranges + [(TEST_DEST, TEST_DEST + len(sample_region))])
    for low, high in old_ranges:
        assert extract_region(trial, 2, low, high - low) == extract_region(image, 2, low, high - low)
    assert extract_region(trial, 2, TEST_DEST, len(sample_region)) == sample_region
    assert trial[:RECORD] == image[:RECORD] and trial[end:] == image[end:]
    assert trial[:4096] == image[:4096] and trial[0x7fe04:] == image[0x7fe04:]
    count = sum(b - a for a, b in old_ranges)
    print(f"{count} original stage-2 loaded bytes identical across {len(old_ranges)} intervals.")
    print(f"New 176-byte load in source range {RECORD:#x}..{end:#x} (exclusive), native routine {len(routine)} bytes.")
    print("First sector, both entry headers, stage lengths and final record preserved.")
    print(f"Stock word sum {factory_word_sum(image):04x}, hypothetical sum {factory_word_sum(trial):04x}.")
    print("Runtime heap reservation, installation, activation and recovery are outside this layout test.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assembler", required=True)
    parser.add_argument("--objcopy", required=True)
    args = parser.parse_args()
    check(args.assembler, args.objcopy)
