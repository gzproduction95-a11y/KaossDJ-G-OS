"""Extract a loaded address range from one stage of the captured Blackfin boot stream."""

import argparse
from hashlib import sha256
from pathlib import Path

from inspect_spi_dump import (
    BLACKFIN_FILL, BLACKFIN_FINAL, BLACKFIN_FIRST, BLACKFIN_HEADER,
    BLACKFIN_IGNORE, blackfin_boot_candidate,
)


def extract_region(image, stage, start, size):
    if stage < 1 or start < 0 or not 0 < size <= 16 * 1024 * 1024 or start + size > 2**32:
        raise ValueError("invalid stage, address, or region size (maximum 16 MiB)")
    stream = blackfin_boot_candidate(image, 0)
    if stream is None or stage > len(stream["entries"]):
        raise ValueError("no verified boot stream with the requested stage")
    result = bytearray(size)
    covered = bytearray(size)
    cursor = stream["entries"][stage - 1]["header_offset"]
    while cursor < stream["end_exclusive"]:
        flags, target, length, argument = BLACKFIN_HEADER.unpack_from(image, cursor)
        payload = cursor + BLACKFIN_HEADER.size
        left = max(target, start)
        right = min(target + length, start + size)
        if left < right and not flags & BLACKFIN_IGNORE:
            count = right - left
            offset = left - target
            if flags & BLACKFIN_FILL:
                phase = offset % 4
                word = argument.to_bytes(4, "little")
                data = (word * ((phase + count + 3) // 4))[phase:phase + count]
            else:
                data = image[payload + offset:payload + offset + count]
            result[left - start:right - start] = data
            covered[left - start:right - start] = b"\x01" * count
        cursor = payload if flags & BLACKFIN_FILL else payload + length
        if flags & BLACKFIN_FINAL or BLACKFIN_HEADER.unpack_from(image, cursor)[0] & BLACKFIN_FIRST:
            break
    missing = covered.find(0)
    if missing != -1:
        raise ValueError(f"stage {stage} does not load address {start + missing:#010x}")
    return bytes(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dump", type=Path)
    parser.add_argument("--stage", type=int, default=2, help="1 = boot initializer, 2 = application")
    parser.add_argument("--address", type=lambda s: int(s, 0), required=True)
    parser.add_argument("--size", type=lambda s: int(s, 0), required=True)
    parser.add_argument("--output", type=Path, required=True, help="new file to create")
    args = parser.parse_args()
    try:
        region = extract_region(args.dump.read_bytes(), args.stage, args.address, args.size)
        with args.output.open("xb") as output:
            output.write(region)
        print(f"{len(region)} bytes, SHA-256 {sha256(region).hexdigest()}")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
