"""Run the factory Standalone callback and its diagnostic overlay as Blackfin CPU ELFs."""

import argparse
import struct
import subprocess
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from check_dsp_mix import (
    A, B, DUMP, DUMP_SHA, ENTRY, HALT, OBJECT, REGIONS, SIM_OPTIONS, STACK,
    call, constant, halfwords, initialize, make_elf, run_elf,
)
from check_dsp_trace_rx import DESCS, FRAMES, OFFSETS, SLOTS, store_word, vectors
from extract_dsp_region import extract_region
from inspect_spi_dump import blackfin_boot_candidate, factory_word_sum

HERE = Path(__file__).resolve().parent
START = 0xE9E7C6
WRAPPER = 0xE9E806
POINTER = 0xE9E8A0
SITE = 0xE9EB62
BATCH = 0x500000
ARM = 0x510000
INPUT = 0x520000
ALLOCATION_SIZE = 12 + FRAMES * 32 + 4
CRC_CANARY = 0xA51FC39B
OPTIONS = [a for a in SIM_OPTIONS if not a.startswith("--watch-cycles-")] + [
    "--memory-region=0xffc00000,0x10000", "--watch-cycles-break=30000000"]
GETTER_LOW = (0x2BC8, 0x2BD8, 0x2CA8, 0x2CB8, 0x2DB0, 0x2DC0,
              0x3A84, 0x3A9C, 0x3A8C, 0x3AA4, 0x0AA0)


def assemble(source, assembler, objcopy, directory):
    asm = directory / "input.S"
    asm.write_text(source)
    obj, raw = directory / "input.o", directory / "text.bin"
    subprocess.run([assembler, "-I", HERE, "-o", obj, asm], check=True)
    subprocess.run([objcopy, "-j", ".text", "-O", "binary", obj, raw], check=True)
    return raw.read_bytes()


def load(reg, value):
    return f"{reg}.L={value & 65535}; {reg}.H={value >> 16};"


def direct_call(source, target):
    disp = (target - source) // 2
    assert target == source + 2 * disp and -(1 << 23) <= disp < 1 << 23
    return halfwords(0xE300 | (disp >> 16 & 255), disp & 65535)


def check_storage_footprint(original, overlay):
    """Measure the observer alone against the saved image, entirely in memory."""
    start, end = 0x70000, 0x71000
    trial = bytearray(original)
    for pos, address, code in ((0x70452, START, overlay), (0x707ee, SITE, direct_call(SITE, WRAPPER))):
        assert start <= pos < pos + len(code) <= end
        assert original[pos:pos+len(code)] == extract_region(original, 2, address, len(code))
        trial[pos:pos+len(code)] = code
        assert extract_region(trial, 2, address, len(code)) == code
    assert blackfin_boot_candidate(trial, 0) == blackfin_boot_candidate(original, 0)
    assert trial[:start] == original[:start] and trial[end:] == original[end:]
    before, after = original[start:end], trial[start:end]
    raised = sum(bin(b & ~a).count("1") for a,b in zip(before, after))
    lowered = sum(bin(a & ~b).count("1") for a,b in zip(before, after))
    assert raised and lowered
    print(f"Observer-only edits in one backed-up sector: {raised} bits 0->1, {lowered} bits 1->0.")
    print(f"Factory word sum {factory_word_sum(original):04x}; observer alone {factory_word_sum(trial):04x}.")
    trial[start:end] = before
    assert trial == original


def equivalence(raw, overlay, asm, sim):
    expected, states = bytearray(), bytearray()
    for mask in range(1 << 11):
        words = [0xCAFEF000 + mask] * 32
        for i in range(11):
            words[2+i] = i+3 if mask & (1 << i) else 0
        states += struct.pack("<32I", *words)
        for i, low in enumerate(GETTER_LOW):
            if words[2+i] == 0:
                words[2+i], words[15+i] = 1, 0xFF800000 + low
        expected += struct.pack("<32I", *words)
    harness = asm(f""".text
{load("SP", STACK)}
{load("P4", 0x400000)}
{load("P5", START)}
{load("P3", ENTRY+0x26)}
R7=2048 (Z);
JUMP (P5);
.org 0x26
P0=P4;
.rept 128
R0=B[P0++] (Z); OUTC R0;
.endr
P4+=32; P4+=32; P4+=32; P4+=32;
R7+=-1; CC=R7==0; IF !CC JUMP again;
R0=0; HLT;
again: JUMP (P5);
""")
    for code in (extract_region(raw, 2, START, 256), overlay[:64] + halfwords(0xF8C3) * 96):
        elf = make_elf([(".states", 0x400000, states), (".main", ENTRY, harness),
                        (".excerpt", START, code + halfwords(0x0053)),
                        (".l1", 0xFFA0B870, extract_region(raw, 2, 0xFFA0B870, 0x600)),
                        (".getter", 0xAD5130, extract_region(raw, 2, 0xAD5130, 10))])
        assert run_elf(sim, OPTIONS, elf, len(expected)) == expected
    print("Both initializer implementations match all 2,048 flag combinations and 65,536 words.")


def emit_bytes(reg, count, label):
    return f"""
{load("R1", count)}
{label}: R0=B[{reg}++] (Z); OUTC R0;
R1+=-1; CC=R1==0; IF !CC JUMP {label};
"""


def run_callbacks(raw, overlay, asm, sim, *, rows=None):
    external = rows is not None
    stock = {k: extract_region(raw, 2, k, size) for k, size in REGIONS}
    ext, ext_size = 0xAD3A60, 0xB27150 - 0xAD3A60
    extended = {4: extract_region(raw, 2, 4, 0x3100-4), ext: extract_region(raw, 2, ext, ext_size)}
    if rows is None:
        rows, _ = vectors()
    count = len(rows) if external else FRAMES
    allocation_size = 16 + 32 * count
    pointers = []
    blocks = len(rows) // 4  # 576 frames plus two extra callbacks after completion.
    incoming = bytearray()
    for i in range(0, blocks * 4, 4):
        if external:
            # Test hardware NEXT_DESC registers; the real selector resolves these
            # descriptors and publishes all four active addresses into OBJECT.
            bank = tuple((i//4 + phase) % 3 for phase in (0,1,2,1))
            desc = [d + 16*((b+2)%3) for d,b in zip(DESCS,bank)]
            active = tuple(0xff800000 + off + 64*b for off,b in zip(OFFSETS,bank))
            pointers.append(active)
            incoming += struct.pack("<4I", *desc)
        for port in (0, 1):
            if external:
                incoming += struct.pack("<I", active[port])
            for row in rows[i:i+4]:
                lane = 2 * port
                incoming += struct.pack("<4I", row[4+lane], row[lane], row[5+lane], row[1+lane])
    expected = b"".join(struct.pack("<8I", *row) for row in rows[:count])
    # The fixture reenacts a host command outside all sound callbacks. One allocation
    # holds both descriptor and payload. A failed request leaves the observer off.
    arm = asm(f""".text
[--SP]=RETS;
R0=3; {load("R1", allocation_size)}
{load("P1", 0xEA0FB0)} CALL (P1);
CC=R0==0; IF CC JUMP done;
P0=R0; R1=R0; R1+=12; [P0]=R1;
{load("R1", count)} [P0+4]=R1;
R1=0; [P0+8]=R1;
{load("R1", allocation_size - 4)} R1=R0+R1; P2=R1;
{load("R1", CRC_CANARY)} [P2]=R1; SSYNC;
{load("P1", POINTER)} [P1]=R0;
done: RETS=[SP++]; RTS;
""")
    setup_banks = ""
    rx = [load("P0", 0xFF800000 + OFFSETS[i]) for i in (0,1)]
    tx = [load("P0", 0xFF800000 + OFFSETS[i]) for i in (2,3)]
    report_banks = ""
    if external:
        setup_banks = "\n".join(f'{load("P0", slot)} R0=[P3++]; [P0]=R0;' for slot in SLOTS)
        rx = ["P0=[P3++];"]*2
        # Report the four actual pointers left by the stock bank selector.
        report_banks = load("P0", OBJECT) + emit_bytes("P0", 16, "pointers")
        tx = [load("P0", OBJECT + n) + "P0=[P0];" for n in (8,12)]
    batch = asm(f""".text
[--SP]=RETS; {load("P3", INPUT)} {load("R7", blocks)}
nextblock: {setup_banks}
{rx[0]}
.rept 16
R0=[P3++]; [P0++]=R0;
.endr
{rx[1]}
.rept 16
R0=[P3++]; [P0++]=R0;
.endr
{load("R0", OBJECT)} {load("P1", 0xE9EB4E)} CALL (P1);
{report_banks}
{tx[0]} {emit_bytes("P0", 64, "tx0")}
{tx[1]} {emit_bytes("P0", 64, "tx1")}
{load("P0", 0xFF900040)} {emit_bytes("P0", 64, "mix")}
R7+=-1; CC=R7==0; IF !CC JUMP nextblock;
RETS=[SP++]; RTS;
""")
    report = asm(f""".text
{load("P0", POINTER)} {emit_bytes("P0", 4, "report_pointer")}
{load("P0", POINTER)} P0=[P0]; R0=P0; CC=R0==0; IF CC JUMP no_buffer;
{emit_bytes("P0", allocation_size, "report_buffer")}
no_buffer: RTS;
""")
    original_audio = {}
    captured = None
    cases = [(mode, False) for mode in ("stock", "off", "on", "moved", "full", "denied")]
    cases += [("stock", True), ("on", True)]
    if external:
        cases = [("stock", True), ("on", True)]
    for mode, tremolo in cases:
        low, mixers, regions = initialize(stock, A, B, 3, 127, False, 0x10000000 if tremolo else None)
        regions = {k:v for k,v in regions.items() if not ext <= k < ext + ext_size}
        regions.update(extended)
        prog = bytearray(constant(14, STACK-0x40) + call(0xEA0858) + call(0x26BC, 0xFF800000))
        # These are original initializers for the signal path under test.
        # initialize supplies either a passthrough adapter or the native Tremolo.
        for factory_init in (0xAD517C, 0xADEBDA, 0xE9D880, 0xFFA0BB62, 0xFFA0BBD6, 0xFFA0BED4, 0xFFA0BD68):
            prog += call(factory_init)
        prog += mixers
        for slot, desc in zip(SLOTS, DESCS):
            prog += store_word(slot, desc+32)
        image = regions[0xE80000]
        assert image[SITE-0xE80000:SITE-0xE80000+4] == direct_call(SITE, 0xE9E792)
        if mode != "stock":
            image[START-0xE80000:START-0xE80000+256] = overlay
            image[SITE-0xE80000:SITE-0xE80000+4] = direct_call(SITE, WRAPPER)
        if mode in ("moved", "denied"):
            size = 256 if mode == "moved" else 0x7D000
            prog += constant(1, size) + call(0xEA0FB0, 3)
        if mode not in ("stock", "off"):
            prog += call(ARM)
        if mode == "full":
            # Simulate an already completed capture handed to the consumer.
            prog += store_word(0xE00028+8, count)
        prog += call(BATCH)
        if mode != "stock":
            prog += call(ARM+0x100)
        prog += halfwords(0x6000, HALT)
        low[:len(prog)] = prog
        elf = make_elf([(".main", ENTRY, low), (".batch", BATCH, batch), (".arm", ARM, arm),
                        (".report", ARM+0x100, report), (".input", INPUT, incoming)] +
                       [(f".b{k:x}", k, value) for k,value in regions.items()])
        stride = 208 if external else 192
        audio_size = blocks * stride
        active = mode in ("on", "moved", "full")
        report_size = (4 if mode != "stock" else 0) + (allocation_size if active else 0)
        output = run_elf(sim, OPTIONS, elf, audio_size+report_size)
        audio, status = output[:audio_size], output[audio_size:]
        if external:
            for i, expected_banks in enumerate(pointers):
                assert struct.unpack_from("<4I", audio, i*stride) == expected_banks
        if mode == "stock":
            original_audio[tremolo] = audio
            if not external:
                assert len(set(audio)) > 128
            continue
        assert audio == original_audio[tremolo], (mode, tremolo)
        ptr, = struct.unpack_from("<I", status)
        if active:
            sample_start, capacity, committed = struct.unpack_from("<3I", status, 4)
            assert ptr == (0xE00130 if mode == "moved" else 0xE00028)
            assert (sample_start, capacity, committed) == (ptr+12, count, count)
            assert status[16:-4] == (bytes(len(expected)) if mode == "full" else expected)
            assert status[-4:] == struct.pack("<I", CRC_CANARY)
            if mode == "on" and (external or not tremolo):
                captured = status[4:]
        else:
            assert ptr == 0
    if external:
        print(f"{blocks} actual four-frame commits, all four modeled DMA bank pointers matched at every callback.")
        return captured
    assert original_audio[True] != original_audio[False]
    print(f"Factory four-frame callback: {blocks} calls in each of eight test cases, including native Tremolo.")
    print(f"SPORT TX and mix buffers match stock, {audio_size} bytes per state.")
    print(f"Heap 3 allocated {allocation_size} bytes and moved/failed as forced. PCM and CRC guard match.")
    return captured


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sim", required=True)
    p.add_argument("--assembler", required=True)
    p.add_argument("--objcopy", required=True)
    p.add_argument("--export", type=Path, help="create a new file containing a simulated descriptor, PCM and CRC guard")
    args = p.parse_args()
    raw = DUMP.read_bytes()
    assert sha256(raw).hexdigest() == DUMP_SHA
    with TemporaryDirectory(prefix="kaoss-observer-") as tmp:
        def asm(source):
            return assemble(source, args.assembler, args.objcopy, Path(tmp))
        overlay = asm((HERE / "dsp_trace_observer.S").read_text())
        sampler = asm((HERE / "dsp_trace_rx.S").read_text())
        assert len(overlay) == 256 and len(sampler) == 92
        assert overlay[0x5C:0x5C+92] == sampler
        assert POINTER % 32 == 0 and overlay[POINTER-START:POINTER-START+32] == bytes(32)
        check_storage_footprint(raw, overlay)
        equivalence(raw, overlay, asm, args.sim)
        captured = run_callbacks(raw, overlay, asm, args.sim)
        if args.export:
            with args.export.open("xb") as output:
                output.write(captured)


if __name__ == "__main__":
    main()
