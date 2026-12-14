"""Run a read-only RX sampler after the original Blackfin DMA pointer selector."""

import argparse
import struct
import subprocess
import tempfile
from hashlib import sha256
from pathlib import Path

from check_dsp_mix import DUMP, DUMP_SHA, ENTRY, HALT, SIM_OPTIONS, call, constant, halfwords, make_elf, readout, run_elf
from check_dsp_return_alignment import Match, identify_alignment, independent_frames
from dsp_trace_capture import decode_capture
from extract_dsp_region import extract_region


SOURCE = Path(__file__).with_name("dsp_trace_rx.S")
OBJECT = 0xFF803D90
STATE = 0x100000
CAPTURE = 0x110010
SAMPLE_INPUT = 0x120000
STACK = 0x18FF00
PRIMITIVE = 0x700000
REPORT = 0x701000
RESULTS = 0x730000
RING = 0xFF800000
FRAMES = 576
GUARD = b"\xd4" * 16
SLOTS = (0xFFC00CC0, 0xFFC00D40, 0xFFC00D00, 0xFFC00D80)
DESCS = (0xFF800330, 0xFF800390, 0xFF800300, 0xFF800360)
OFFSETS = (0, 0x180, 0xC0, 0x240)
SAVED = {4: 0x41414141, 5: 0x52525252, 6: 0x63636363, 7: 0x74747474,
         11: 0x31313130, 12: 0x42424240, 13: 0x53535350, 15: 0x182010}
ABI_WORDS = struct.Struct("<11I")


def assemble(source, assembler, objcopy, directory):
    obj = directory / "routine.o"
    result = directory / "routine.bin"
    subprocess.run([assembler, "-o", obj, source], check=True)
    subprocess.run([objcopy, "-O", "binary", "-j", ".text", obj, result], check=True)
    return result.read_bytes()


def store_word(dst, value):
    return constant(9, dst) + constant(0, value) + halfwords(0x9308)


def to_raw24(sample, frame, lane):
    low = (13 + 71 * frame + 41 * lane) & 255
    return ((sample << 8) | low) & 0xFFFFFFFF


def vectors():
    adc = independent_frames(FRAMES + 8)
    pick = (3, 2, 0, 1)
    delay = (15, 15, 24, 24)
    gain = (-0.75, 0.75, 1.25, 1.25)
    returned = [[round(adc[t-d][src]*g) if t >= d else 0 for src, d, g in zip(pick, delay, gain)]
                for t in range(len(adc))]
    words = [tuple(to_raw24(x, t, ch) for ch, x in enumerate(a + b))
             for t, (a, b) in enumerate(zip(adc, returned))]
    return words, [Match(src, d, 1 if g > 0 else -1) for src, d, g in zip(pick, delay, gain)]


def test(sim, assembler, objcopy):
    firmware = DUMP.read_bytes()
    assert sha256(firmware).hexdigest() == DUMP_SHA
    words, expected_map = vectors()
    with tempfile.TemporaryDirectory(prefix="kaoss-trace-") as tmp:
        directory = Path(tmp)
        kernel = assemble(SOURCE, assembler, objcopy, directory)
        # This fixture snapshots the return value and registers before touching
        # the stack. The sampler itself doesn't write the fixture status area.
        asm = directory / "snapshot.S"
        stores = "\n".join(f"[P0++] = {reg};" for reg in
                           ("R0", "R1", "R4", "R5", "R6", "R7", "P3", "P4", "P5", "FP", "SP"))
        asm.write_text(f".text\nP0.L = {RESULTS & 65535};\nP0.H = {RESULTS >> 16};\n{stores}\nRTS;\n")
        snapshot = assemble(asm, assembler, objcopy, directory)

    status = struct.pack("<3I", CAPTURE, FRAMES + 2, 0)
    capture_space = GUARD + b"\xac" * ((FRAMES + 2) * 32) + GUARD
    ring = bytearray((91 + 57 * i) & 255 for i in range(0x300))
    initial_ring = bytes(ring)
    inputs = bytearray()
    checks = bytearray()
    prog = bytearray(constant(14, STACK))
    prog += call(0x26BC, RING)  # Factory descriptor setup in virtual MMR memory.
    for reg, seed in SAVED.items():
        prog += constant(reg, seed)

    def capture_one(obj):
        return constant(1, STATE) + call(PRIMITIVE, obj) + call(REPORT)

    block_report = readout(((RESULTS, ABI_WORDS.size), (STATE, 12), (OBJECT, 16), (RING, 0x300)))
    data_report = readout(((CAPTURE - 16, len(capture_space)),))
    report_addr = REPORT + 0x100
    abi_sentinels = [*SAVED.values(), STACK]

    for blk in range(len(words) // 4):
        # Advance four virtual hardware NEXT_DESC registers independently. Real
        # firmware's FFA09A6C resolves [desc+0xC] into the processing object.
        bank_ids = tuple((blk + phase) % 3 for phase in (0, 1, 2, 1))
        pointers = tuple(RING + offset + 64 * bank for offset, bank in zip(OFFSETS, bank_ids))
        for slot, desc, bank in zip(SLOTS, DESCS, bank_ids):
            prog += store_word(slot, desc + 16 * ((bank + 2) % 3))
        for port in range(2):
            incoming = []
            for frame in words[blk*4:blk*4+4]:
                left = port * 2
                incoming.extend((frame[4+left], frame[left], frame[5+left], frame[1+left]))
            packed = struct.pack("<16I", *incoming)
            prog += constant(9, SAMPLE_INPUT + len(inputs)) + constant(8, pointers[port])
            prog += halfwords(0x9008, 0x9200) * 16  # R0=[P1++]; [P0++]=R0
            inputs += packed
            offset = pointers[port] - RING
            ring[offset:offset + 64] = packed
        prog += call(0xFFA09A6C, OBJECT) + capture_one(OBJECT) + call(report_addr)
        written = 4 if blk*4 < FRAMES else 0
        checks += ABI_WORDS.pack(written, STATE, *abi_sentinels)
        checks += struct.pack("<3I4I", CAPTURE, FRAMES+2, min(FRAMES, blk*4+4), *pointers)
        checks += ring
    # Adversarial counts and 0..3 remaining: no read of a bogus callback object
    # and no payload write are allowed in any of these cases.
    for capacity, committed in ((0, 0), (3, 0), (577, 576), (579, 576), (4, 8), (12, 0xFFFFFFFF)):
        prog += store_word(STATE+4, capacity) + store_word(STATE+8, committed)
        prog += capture_one(0x90000000) + call(report_addr)
        checks += ABI_WORDS.pack(0, STATE, *abi_sentinels)
        checks += struct.pack("<3I4I", CAPTURE, capacity, committed, *pointers)
        checks += ring
    # The large readout lives after the per-block reporter; the testcase compares
    # the entire capture including unused final rows and canaries.
    final_addr = report_addr + len(block_report) + 2
    prog += call(final_addr) + halfwords(0x6000, HALT)
    routines = block_report + halfwords(0x0010) + data_report + halfwords(0x0010)
    elf = make_elf([
        (".harness", ENTRY, prog), (".init", 0x26BC, extract_region(firmware, 2, 0x26BC, 0x258)),
        (".selector", 0xFFA09A6C, extract_region(firmware, 2, 0xFFA09A6C, 0x40)),
        (".state", STATE, status), (".ring", RING, initial_ring), (".input", SAMPLE_INPUT, inputs),
        (".capture", CAPTURE-16, capture_space), (".kernel", PRIMITIVE, kernel), (".snapshot", REPORT, snapshot),
        (".report", report_addr, routines)])
    # The status area must stay outside the observation program.
    assert RESULTS >= report_addr + len(routines) or RESULTS + ABI_WORDS.size <= report_addr
    opts = [arg for arg in SIM_OPTIONS if not arg.startswith("--watch-cycles-")]
    opts += ["--memory-region=0xffc00000,0x10000", "--watch-cycles-break=3000000"]
    output = run_elf(sim, opts, elf, len(checks)+len(capture_space))
    actual_checks = output[:len(checks)]
    if actual_checks != checks:
        where = next(i for i, (got, expected) in enumerate(zip(actual_checks, checks)) if got != expected)
        raise AssertionError(f"ABI, capture progress, active DMA pointers or ring contents differ at byte {where}")
    observed = output[len(checks):]
    assert observed[:16] == observed[-16:] == GUARD
    payload = observed[16:16+FRAMES*32]
    assert observed[16+FRAMES*32:-16] == b"\xac" * 64
    assert payload == b"".join(struct.pack("<8I", *f) for f in words[:FRAMES])
    for lane in range(8):
        assert set(payload[4*lane::32]) == set(range(256))
    record_size = ABI_WORDS.size + 12 + 16 + len(ring)
    committed_offset = (FRAMES//4 - 1) * record_size + ABI_WORDS.size
    descriptor = actual_checks[committed_offset:committed_offset+12]
    adc, returned = decode_capture(descriptor, payload)
    assert identify_alignment(adc, returned) == expected_map
    print(f"{len(kernel)}-byte sampler; {FRAMES} contiguous frames, {len(payload)} bytes with all low bits preserved.")
    print("Three-bank rotations: all four pointers and 768 ring bytes match at every callback. ABI/gaps/canaries pass.")
    print("Capacity tail/full/overfull: no partial commits and no callback-object dereference. Alignment:", expected_map)
    return descriptor, payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sim", required=True)
    parser.add_argument("--assembler", required=True)
    parser.add_argument("--objcopy", required=True)
    parser.add_argument("--export", type=Path, help="write a simulated descriptor and payload into a new directory")
    args = parser.parse_args()
    descriptor, payload = test(args.sim, args.assembler, args.objcopy)
    if args.export:
        args.export.mkdir()
        (args.export / "simulated-descriptor.bin").write_bytes(descriptor)
        (args.export / "simulated-payload.bin").write_bytes(payload)
