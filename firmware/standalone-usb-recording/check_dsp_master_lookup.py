"""Execute all 128 factory Master knob lookups in the GNU Blackfin simulator."""

import argparse
import re
import struct
import subprocess
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from check_dsp_mix import DUMP, DUMP_SHA, ENTRY, HALT, call, constant, halfwords, make_elf
from extract_dsp_region import extract_region


def check(simulator):
    stock = DUMP.read_bytes()
    if sha256(stock).hexdigest() != DUMP_SHA:
        raise ValueError("unexpected SPI capture")
    function = 0xE9DAC0
    table = 0xE83F80
    destination = 0xFF803C0C
    factory_table = extract_region(stock, 2, table, 128 * 4)
    gains = struct.unpack("<128I", factory_table)
    # The non-monotonic order makes a stale result easy to distinguish.
    positions = [(i * 37) % 128 for i in range(128)]
    program = bytearray()
    for position in positions:
        program.extend(call(function, position))
        program.extend(constant(8, destination))
        program.extend(halfwords(0x9100, 0xF800))  # R0 = [P0]; DBG R0
    program.extend(halfwords(0x6000, HALT))
    fixture = make_elf([
        (".harness", ENTRY, program),
        (".lookup", function, extract_region(stock, 2, function, 26)),
        (".gains", table, factory_table),
        (".result", destination, bytes.fromhex("ef be ad de")),
    ])
    with TemporaryDirectory() as directory:
        target = Path(directory) / "master-knob.elf"
        target.write_bytes(fixture)
        result = subprocess.run([
            simulator, "--environment=virtual", "--model=bf527",
            "--memory-region=0xff800000,0x10000", str(target),
        ], capture_output=True, text=True, timeout=15, check=True)
    values = [int(text, 16) for text in re.findall(r"^DBG : R0 = 0x([0-9a-f]+)$",
                                                    result.stdout, flags=re.MULTILINE)]
    if values != [gains[position] for position in positions]:
        raise ValueError(f"factory lookup mismatch ({len(values)} reported values)")
    if gains[0] != 0 or gains[-1] != 0x7FFFFFFF or gains != tuple(sorted(gains)):
        raise ValueError("unexpected factory curve endpoints or ordering")
    print(f"128/128 original lookups stored the exact factory gain at {destination:#010x}.")
    print("Knob 0, 64, 127:", ", ".join(f"{gains[i]:#010x}" for i in (0, 64, 127)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("simulator", help="path to the GNU bfin-elf-run executable")
    check(parser.parse_args().simulator)
