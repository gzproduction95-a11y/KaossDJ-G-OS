"""Run original KAOSS DJ 1.06 preset 52 control and coefficient routines offline."""

import argparse
import csv
from itertools import groupby
from pathlib import Path
import struct

from read_fx import COUNT, FIRST, HERE, INDEX, SIZE, STRIDE, dsp, extract_region

WORK = 0xE938A4
TAPE = WORK + 12 + FIRST + STRIDE
FILTER = TAPE - STRIDE
TAPE_COEFFICIENTS = 0xFF8013FC
FILTER_COEFFICIENTS = 0xFF8011A4
FIELDS = (
    (TAPE + 12, 2),  # TimeRatio, fixed point with eight fractional bits
    (TAPE + 32, 2),  # Feedback
    (FILTER + 14, 4),  # Fc and Resonance
    (TAPE + 38, 2),  # Trim
    (TAPE_COEFFICIENTS + 0x8C, 8),  # Delay targets, twelve fractional bits
    (TAPE_COEFFICIENTS + 0x40, 8),  # Feedback coefficients, both taps
    (TAPE_COEFFICIENTS + 0x18, 4),  # Trim coefficient
    (0xFF900098, 4),  # Touch source as used by the effects engine
    (0xFF801F10, 4),  # Pending effect graph transition, consumed outside this fixture
    (FILTER_COEFFICIENTS + 0x3C, 4),  # Fc input to the filter processor
    (FILTER_COEFFICIENTS + 0x50, 4),  # Resonance coefficient
)
ROW = struct.Struct("<5H9I")
COLUMNS = ("x", "y", "touch", "TimeRatio_raw", "Feedback_raw", "Filter_Fc_raw",
           "Filter_Resonance_raw", "TapeEcho_Trim_raw", "tap1_delay_Q12", "tap2_delay_Q12",
           "feedback1_Q31", "feedback2_Q31", "trim_coefficient_raw", "effective_touch",
           "pending_graph_command", "filter_fc_coefficient_raw", "filter_resonance_coefficient_raw")


class Fixture:
    def __init__(self, simulator):
        self.simulator = simulator
        stock = dsp.DUMP.read_bytes()
        assert dsp.sha256(stock).hexdigest() == dsp.DUMP_SHA
        layout = ((0x2000, 0x1000), (0xAD3000, 0xB27150 - 0xAD3000),
                  (0xE80000, 0x21754), (0xFF800000, 0x3FA0),
                  (0xFF900000, 0x3F70), (0xFFA00000, 0xC000))
        self.sections = {a: extract_region(stock, 2, a, n) for a, n in layout}
        index = extract_region(stock, 2, INDEX, COUNT * 4)
        address, = struct.unpack_from("<I", index, 51 * 4)
        self.preset_address = address
        self.preset = extract_region(stock, 2, address, SIZE)
        assert self.preset[1:17].split(b"\0")[0].strip() == b"Dub Echo"
        assert self.preset[FIRST] == 9 and self.preset[FIRST + STRIDE] == 35

    def run(self, events, *, rate=48000, bpm=12000, hold=False, edited=False, bank=0, sync=True):
        sections = {a: bytearray(d) for a, d in self.sections.items()}

        def put(address, data):
            for base, section in sections.items():
                if base <= address and address + len(data) <= base + len(section):
                    offset = address - base
                    section[offset:offset + len(data)] = data
                    return
            raise ValueError(f"Outside test image at {address:#x}")

        def words(address, *values):
            put(address, struct.pack(f"<{len(values)}I", *values))

        words(0xE93870, WORK, 0xE93800, 0xE93CB0, INDEX, 0xAD6948)
        words(0xE93888, {44100: 0, 48000: 1}[rate])
        assert 0 <= bank < 6
        put(0xE9389A, bytes([bank]))
        put(WORK + 1, bytes([hold]))
        # Seed switch state. The normal preset loader copies the full 1024 bytes.
        put(0xFF803198, b"\xff" * 8)
        put(0xFF8031AA, b"\xff" * 6)
        if not sync:
            offset = FIRST + STRIDE + 10 + 2 * 2
            assert self.preset[offset:offset + 2] == b"\0\1"
            put(self.preset_address + offset, b"\0\0")
        if edited:
            # Edit only the four 16-bit endpoint bytes in each of six banks.
            # ADDDD0 reads one bank per mode. All six original pairs are identical.
            for bank in range(6):
                offset = 0x122 + 4 + bank * 4
                assert self.preset[offset:offset + 4] == struct.pack("<HH", 50, 78)
                put(self.preset_address + offset, struct.pack("<HH", 42, 64))

        # The runtime's locks are single-threaded here. Clear the pending command
        # at sleep boundaries so the loader can advance without the audio task.
        # The graph-activation flag stays clear. This test does not run audio.
        for address in (0xFFA08078, 0xFFA082C0):
            put(address, dsp.halfwords(0x0010))
        put(0xFFA0844C, dsp.constant(0, 0) + dsp.constant(9, 0xFF801F10)
            + dsp.halfwords(0x9308, 0x0010))
        put(0x26A8, dsp.constant(0, 1) + dsp.halfwords(0x0010))

        code = bytearray(dsp.constant(14, dsp.STACK - 128))
        code += dsp.call(0xAD517C)  # Factory FX work buffer constructor
        code += dsp.call(0xFFA09DB0, bpm)
        code += dsp.call(0xADEE8C, 51)
        for x, y, press in events:
            # The stock caller expands seven bits as (v << 9) + (v << 2).
            code += dsp.constant(0, 516 * x)
            code += dsp.constant(1, 516 * y)
            code += dsp.constant(2, 0xFFFF if press else 0)
            code += dsp.call(0xADE58E)
            code += dsp.readout(FIELDS)
        code += dsp.halfwords(0x6000, dsp.HALT)
        assert dsp.ENTRY + len(code) < dsp.STACK - 1024
        elf = dsp.make_elf([(".test", dsp.ENTRY, code)] +
                           [(f".section_{a:x}", a, d) for a, d in sections.items()])
        options = dsp.SIM_OPTIONS[:-1] + ("--watch-cycles-break=6000000",)
        result = dsp.run_elf(self.simulator, options, elf, ROW.size * len(events))
        return [(*event, *row) for event, row in zip(events, ROW.iter_unpack(result))]


def scan(fixture, axis, fixed, **options):
    events = [(p, fixed, 1) if axis == "X" else (fixed, p, 1) for p in range(128)]
    # Split to keep the generated test code away from its stack.
    result = []
    for start in range(0, 128, 48):
        # Seed the last preceding position so change suppression has the same state.
        prior = events[max(0, start - 1):start]
        result.extend(fixture.run(prior + events[start:start + 48], **options)[len(prior):])
    return result


def verify(fixture):
    x = scan(fixture, "X", 64)
    y = scan(fixture, "Y", 64)
    assert all(r[8] == r[9] and r[8] % 4096 == 0 for r in x)
    assert all(r[10] == r[11] for r in y)
    assert all(a[8] >= b[8] for a, b in zip(x, x[1:]))
    assert all(a[4] <= b[4] and a[5] <= b[5] and a[6] >= b[6] and a[7] <= b[7]
               for a, b in zip(y, y[1:]))
    assert {row[3] for row in y} == {x[64][3]}
    assert {row[8] for row in y} == {x[64][8]}
    assert {row[4:8] for row in x} == {y[64][4:8]}
    for point, (xr, yr) in enumerate(zip(x, y)):
        assert xr[3] == 15 * 256 + (127 - point) * (7 * 256) // 127
        expected_y = (
            50 * 256 + point * (28 * 256) // 127,
            61 * 256 + point * (35 * 256) // 127,
            74 * 256 + (127 - point) * (3 * 256) // 127,
            min(100 * 256, (2 * point) * (100 * 256) // 127),
        )
        assert yr[4:8] == expected_y, (point, yr[4:8], expected_y)
    assert x[0][8] == 48000 * 4096 and x[-1][8] == 3000 * 4096
    assert y[0][4:8] == (50 * 256, 61 * 256, 77 * 256, 0)
    assert y[-1][4:8] == (78 * 256, 96 * 256, 74 * 256, 100 * 256)
    assert all(r[15] == r[5] << 8 for r in y)
    assert y[0][12] == 0 and y[64][12] == y[127][12] == 2147483647
    assert all(a[16] >= b[16] for a, b in zip(y, y[1:]))

    for rate, bpm, longest, shortest in ((44100, 12000, 44100, 2756),
                                         (48000, 9000, 64000, 4000),
                                         (48000, 14000, 41140, 2571)):
        a, b = fixture.run([(0, 64, 1), (127, 64, 1)], rate=rate, bpm=bpm)
        assert (a[8] >> 12, b[8] >> 12) == (longest, shortest)

    crossed = fixture.run([(px, py, 1) for px in (0, 31, 63, 64, 96, 127)
                           for py in (0, 31, 63, 64, 96, 127)])
    assert all(r[3] == x[r[0]][3] and r[8:10] == x[r[0]][8:10] and r[4:8] == y[r[1]][4:8]
               for r in crossed)
    for hold in (False, True):
        pressed, lifted, returned = fixture.run([(64, 100, 1), (64, 100, 0), (64, 100, 1)], hold=hold)
        assert pressed[3:13] == lifted[3:13] == returned[3:13]
        assert (pressed[13], lifted[13], returned[13]) == (0x7FFF0000, 0x7FFF0000 if hold else 0, 0x7FFF0000)
        assert (pressed[14], lifted[14], returned[14]) == (0xF0, 0xF0 if hold else 0x0F, 0xF0)
    bank_cases = [(0, 0, 1), (64, 64, 1), (127, 127, 1)]
    bank0 = fixture.run(bank_cases)
    for bank in range(1, 6):
        assert fixture.run(bank_cases, bank=bank) == bank0
    free = fixture.run(bank_cases, sync=False)
    free_other_bpm = fixture.run(bank_cases, sync=False, bpm=9000)
    assert free == free_other_bpm and len({r[8:10] for r in free}) == 1
    print("SyncOn disabled in the temporary preset, tap targets in samples:", [r[8] / 4096 for r in free])

    edited = scan(fixture, "Y", 64, edited=True)
    assert [r[4] for r in (edited[0], edited[-1])] == [42 * 256, 64 * 256]
    assert all(a[:4] == b[:4] and a[5:10] == b[5:10] and a[12:] == b[12:]
               for a, b in zip(y, edited))
    assert all(a[10] > b[10] for a, b in zip(y, edited))
    ranges = [(part[0][0], part[-1][0], delay >> 12)
              for delay, group in groupby(x, lambda row: row[8])
              for part in [list(group)]]
    print("X step ranges at 48 kHz and 120 BPM:", ranges)
    print("Verified all 128 X and 128 Y values, 36 crossed points, 4 rate/BPM cases, touch and Hold.")
    print("Changing only the preset Y-to-Feedback endpoints lowers feedback at every Y position.")
    return x, y, edited


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sim", type=Path, required=True)
    parser.add_argument("--csv", type=Path)
    args = parser.parse_args()
    results = verify(Fixture(args.sim))
    if args.csv:
        with args.csv.open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(("scan", *COLUMNS))
            for name, result in zip(("factory_X", "factory_Y", "edited_Y"), results):
                writer.writerows((name, *row) for row in result)
