"""Check module registry and heap reservation in a hypothetical R8 image in RAM."""

import argparse
from pathlib import Path
import struct
from tempfile import TemporaryDirectory

from fx_lab import (Engine, LAB, MODULES, PRESET_RECORD, SIZE, Resident, assemble, dsp,
                    extract_region, load_recipe, module_data, packed_frames)
from check_dsp_trace_layout import header, loaded_ranges
from dsp_r9_layout import CHECKSUM, stream_offset
from inspect_spi_dump import BLACKFIN_FILL, BLACKFIN_FINAL, BLACKFIN_HEADER, factory_word_sum

BASE = 0xE7F400
HEAP_START = 0xE00000
HEAP_LENGTH = 0xE8242C
BASELINE = "5db7b39710ab97dd2629abd994bf4ba69db35537aec6325be3b5103479fb79fb"
R8 = LAB.parents[1] / "固件交付" / "KDP8-R8" / "KDP8_R8_DSP.bin"


def pack_preset_window(r8, recipe):
    """Keep the surrounding boot records at their original flash offsets."""
    flash, stop = 0x1BF4C, 0x1C484
    start, end = 0xAED714, 0xAEDCD8
    candidate = bytearray(extract_region(r8, 2, start, end - start))
    offset = PRESET_RECORD - start
    old = bytes(candidate[offset:offset + SIZE])
    assert old[1:9] == b"Dub Echo" and len(recipe) == SIZE
    candidate[offset:offset + SIZE] = recipe

    part = cursor = 0
    stream = bytearray()
    while cursor < len(candidate):
        word = candidate[cursor:cursor + 4]
        repeated = 4
        while cursor + repeated < len(candidate) and candidate[cursor + repeated:cursor + repeated + 4] == word:
            repeated += 4
        if repeated >= 32:
            if cursor > part:
                stream += header(1, start + part, cursor - part) + candidate[part:cursor]
            stream += header(1 | BLACKFIN_FILL, start + cursor, repeated, int.from_bytes(word, "little"))
            part = cursor + repeated
        cursor += repeated
    if part < len(candidate):
        stream += header(1, start + part, len(candidate) - part) + candidate[part:]
    remaining = stop - flash - len(stream)
    assert remaining >= 16 and (remaining - 16) % 4 == 0
    # An ordinary repeated write of already-loaded bytes fills the fixed-size
    # window. The following original record starts at exactly the same offset.
    stream += header(1, start, remaining - 16) + candidate[:remaining - 16]
    assert len(stream) == stop - flash
    return flash, stop, stream, (PRESET_RECORD, old, recipe)


def check_layout(r8, routine, recipe):
    assert dsp.sha256(r8).hexdigest() == BASELINE
    stream, intervals = loaded_ranges(r8)
    final_offset = stream["end_exclusive"] - 16
    final = r8[final_offset:final_offset + 16]
    assert BLACKFIN_HEADER.unpack(final)[0] & BLACKFIN_FINAL
    assert r8[final_offset + 16:CHECKSUM] == b"\xff" * (CHECKSUM - final_offset - 16)
    old_table = extract_region(r8, 2, MODULES, 45 * 4)
    metadata = module_data(old_table, BASE, BASE + 280)
    assert len(metadata) == 280
    payload = metadata + routine
    assert len(payload) <= 512 and len(payload) % 2 == 0
    assert all(not (start < BASE + len(payload) and stop > BASE) for start, stop in intervals)
    trailer = header(1, BASE, len(payload)) + payload + final
    assert final_offset + len(trailer) <= CHECKSUM
    tracked = [
        (HEAP_LENGTH, struct.pack("<I", 0x7F5FF), struct.pack("<I", BASE - HEAP_START - 1)),
        (0xB025F4, dsp.constant(8, MODULES), dsp.constant(8, BASE)),
        (0xFFA0A714, dsp.constant(9, MODULES), dsp.constant(9, BASE)),
    ]
    image = bytearray(r8)
    for loaded, old, new in tracked:
        offset = stream_offset(r8, loaded, len(old))
        assert r8[offset:offset + len(old)] == old and len(old) == len(new)
        image[offset:offset + len(old)] = new
    start, stop, preset_stream, preset_patch = pack_preset_window(r8, recipe)
    image[start:stop] = preset_stream
    tracked.append(preset_patch)
    image[final_offset:CHECKSUM] = trailer.ljust(CHECKSUM - final_offset, b"\xff")
    image[CHECKSUM:CHECKSUM + 2] = bytes(2)
    image[CHECKSUM:CHECKSUM + 2] = struct.pack("<H", (-factory_word_sum(image)) & 0xFFFF)
    assert factory_word_sum(image) == 0
    image = bytes(image)
    new_stream, new_intervals = loaded_ranges(image)
    assert new_stream["entries"] == stream["entries"]
    assert new_intervals == sorted(intervals + [(BASE, BASE + len(payload))])
    assert new_stream["end_exclusive"] == final_offset + len(trailer)
    assert extract_region(image, 2, BASE, len(payload)) == payload
    for lo, hi in intervals:
        data = bytearray(extract_region(r8, 2, lo, hi - lo))
        for location, before, after in tracked:
            if lo <= location < hi:
                data[location - lo:location - lo + len(after)] = after
        assert extract_region(image, 2, lo, hi - lo) == data
    sectors = [hex(i) for i in range(0, len(r8), 4096) if r8[i:i + 4096] != image[i:i + 4096]]
    print("R8 in-memory boot check:", len(payload), "new bytes, affected flash sectors", sectors)
    print("Checksum, original loader entry points and unrelated load bytes match. "
          "Program 52 loads directly from the rewritten preset records.")
    return image, payload


def check_allocator(sim, image, payload):
    sizes = (18448, 0x10000, 0x60000, 0x8000, 0x1000, 0x100, 0x20, 0x10, 0x2800) + (8,) * 12
    report = 0x4A0000
    code = bytearray(dsp.constant(14, dsp.STACK - 128) + dsp.call(0xEA0858))
    for index, size in enumerate(sizes):
        code += dsp.constant(1, size) + dsp.call(0xEA0FB0, 3)
        code += dsp.constant(8, report + 4 * index) + dsp.halfwords(0x9300)
    code += dsp.readout(((report, 4 * len(sizes)), (BASE, len(payload)))) + dsp.halfwords(0x6000, dsp.HALT)
    ranges = ((0xE80000, 0x21754), (0xFF800000, 0x3FA0), (0xFF900000, 0x3F70), (0xFFA00000, 0xC000))
    elf = dsp.make_elf([(".allocator_test", dsp.ENTRY, code), (".fx_resident", BASE, payload)] +
                       [(f".resident_{a:x}", a, extract_region(image, 2, a, n)) for a, n in ranges])
    opts = dsp.SIM_OPTIONS[:-1] + ("--watch-cycles-break=3500000",)
    output = dsp.run_elf(sim, opts, elf, 4 * len(sizes) + len(payload))
    allocations = struct.unpack_from(f"<{len(sizes)}I", output)
    assert allocations[0] == 0xE00028 and 0 in allocations and any(allocations[1:])
    assert all(a == 0 or HEAP_START <= a < a + size <= BASE for a, size in zip(allocations, sizes))
    assert output[4 * len(sizes):] == payload
    print(f"Stock allocator: {sum(a != 0 for a in allocations)} successes, "
          f"{allocations.count(0)} expected refusals, module data unchanged.")


def check_resident_audio(engine, image, payload):
    recipe = engine.compile(*load_recipe(LAB / "crush_echo.json"))
    sample = packed_frames([(0, 0)] * 3000 + [(0x08000000, -0x04000000)] * 48 +
                           [(0, 0)] * 28000)
    bench = engine.run(recipe, sample, xy=(90, 100))
    resident = engine.run(recipe, sample, xy=(90, 100), resident=Resident(image, BASE, BASE + 280, len(payload)))
    assert resident.pcm == bench.pcm and resident.slots == bench.slots
    assert any(resident.pcm[16000 * 8:])
    print("The original audio worker registered and ran the R8 resident module. "
          f"All {len(resident.pcm) // 8} stereo frames match the bench load address.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sim", required=True, type=Path)
    parser.add_argument("--assembler", required=True, type=Path)
    parser.add_argument("--objcopy", required=True, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="kdj-fx-layout-") as work:
        routine = assemble(LAB / "bit_depth.S", args.assembler, args.objcopy, Path(work))
    engine = Engine(args.sim, args.assembler, args.objcopy)
    recipe = engine.compile(*load_recipe(LAB / "crush_echo.json"))
    trial, resident = check_layout(R8.read_bytes(), routine, recipe)
    check_allocator(args.sim, trial, resident)
    check_resident_audio(engine, trial, resident)
