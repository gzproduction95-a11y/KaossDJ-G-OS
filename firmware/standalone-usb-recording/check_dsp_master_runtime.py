"""Run a single-SPI-sector placement of the Standalone Master data path; temporary CPU ELFs only."""
import argparse
import struct
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from check_dsp_gain_reconstruction import reference
from check_dsp_mix import A, B, DUMP, DUMP_SHA, ENTRY, HALT, OBJECT, REGIONS, STACK, call, constant, halfwords, initialize, make_elf, readout, run_elf
from check_dsp_trace_observer import GETTER_LOW, OPTIONS, assemble, load
from check_dsp_trace_rx import DESCS, OFFSETS, SLOTS, store_word
from check_dsp_trace_tx import FIFO, FIFO_STATE, stock_queue_fixture
from extract_dsp_region import extract_region
from inspect_spi_dump import blackfin_boot_candidate, factory_word_sum

HERE = Path(__file__).resolve().parent
BASE = 0xE9E648
POINTER = 0xE9E918
SUM_WORD = 0xE9E9A6
PATCHES = ((0xE9E648, 0xE9E64A), (0xE9E672, 0xE9E69C), (0xE9E6E2, 0xE9E6E4),
           (0xE9E718, 0xE9E750), (0xE9E79A, 0xE9E9A8), (0xE9EB04, 0xE9EB06))
BATCH = 0x500000
INPUT = 0x520000
UART_INPUT = 0x530000
UART_OBJECT = 0x480000
UART_REPLY_BYTES = 384
PREPARE_HISTORY = 0x510000  # Test-only placement of the non-realtime setup routine.
RESIDENT_HISTORY = 0xE7FE00
RESIDENT_GATE = RESIDENT_HISTORY + 0x100
GATE_ASSEMBLER_FLAG = ".set MASTER_GATE,1\n"
BLOCKS = 32
SERIAL_BASE = 0x70452 - 0xE9E7C6


def banks(delay, switch, *, adc_frames=None, count=BLOCKS, constant_gain=None):
    old, trial = bytearray(), bytearray()
    previous = []
    for block in range(count):
        packed = [[], []]
        candidate = [[], []]
        for step in range(4):
            i = block*4 + step
            if adc_frames is None:
                a = tuple(((i * (0x12345 + 129*ch) + 0x145fed*ch + 63) % 0xCC1059) - 0x66082C for ch in (0, 1))
                b = tuple(((i * (0x21563 + 33*ch) + 0x41203*ch) % 0xA01235) - 0x50091A for ch in (0, 1))
            else:
                a, b = adc_frames[i]
            previous.append(a)
            delayed = previous[i-delay] if i >= delay else (0, 0)
            gains = (0, 8192, 16001, -32768, 8191, -1, 47, 32767)
            g = gains[block % len(gains)] if constant_gain is None else constant_gain
            for ch in (0, 1):
                # Hardware lane/sign/return marker scale are explicit board-model inputs.
                orig = reference(delayed[ch], g)
                for buf, mark in ((packed, orig), (candidate, g if block >= switch else orig)):
                    buf[0].extend(((b[ch] << 8) | ((i+ch) & 255), (b[ch] << 8) | 0x65))
                    buf[1].extend(((mark << 8) | ((i+ch) & 255), (a[ch] << 8) | 0x9A))
        for dst, buf in ((old, packed), (trial, candidate)):
            dst.extend(struct.pack("<32I", *(x & 0xffffffff for x in buf[0]+buf[1])))
    return old, trial


def source(raw):
    image = {k: extract_region(raw, 2, k, size) for k, size in REGIONS}
    low = 0xAD3A60
    extension = {4: extract_region(raw, 2, 4, 0x3100-4), low: extract_region(raw, 2, low, 0xB27150-low)}
    return image, extension


def read_block(reg, address, size):
    return f"""{load(reg, address)}
.rept {size}
R0=B[{reg}++] (Z); OUTC R0;
.endr
"""


def fixture(factory, ext, overlay, asm, input_bytes, delay, switch, route, tremolo, *, configured,
            preallocate=0, report_pointer=False, installed=False, gate_commands=None, blocks=BLOCKS, master=127, serial_bytes=False, inspect=()):
    # installed=True loads the code directly from the simulated flash's boot records.
    stock = overlay is None and not installed
    low, setup, regions = initialize(factory, A, B, route, master, False, 0x10000000 if tremolo else None)
    regions = {k:v for k,v in regions.items() if not 0xAD3A60 <= k < 0xB27150}
    regions.update(ext)
    if overlay is not None:
        hi = regions[0xE80000]
        for begin, end in PATCHES:
            hi[begin-0xE80000:end-0xE80000] = overlay[begin-BASE:end-BASE]
    resident_gate = gate_commands is not None
    assert not resident_gate or installed
    prepare_address = RESIDENT_HISTORY if resident_gate else PREPARE_HISTORY
    main = bytearray(constant(14, STACK-0x40) + call(0xEA0858) + call(0x26BC, 0xFF800000))
    for address in (0xAD517C, 0xADEBDA, 0xE9D880, 0xFFA0BB62, 0xFFA0BBD6, 0xFFA0BED4, 0xFFA0BD68):
        main += call(address)
    main += setup
    for slot, desc in zip(SLOTS, DESCS):
        main += store_word(slot, desc+32)
    if resident_gate:
        for address, value in ((0xff803500, 0x691000), (0x6910b8, 0x690000), (0x690020, 0x690020),
                               (0x690030, 1), (0x690034, 1)):
            main += store_word(address, value)
        for field in range(FIFO_STATE, FIFO_STATE+16, 4):
            main += store_word(field, 0)
    if configured and not stock:
        if preallocate:
            main += constant(1, preallocate) + call(0xEA0FB0, 3)
        if not resident_gate:
            main += call(prepare_address, delay)
    main += call(BATCH)
    if resident_gate:
        main += readout(((FIFO_STATE, 16), (FIFO, UART_REPLY_BYTES)))
    if inspect:
        main += readout(inspect)
    if report_pointer:
        main += call(PREPARE_HISTORY + 0x100) + call(prepare_address, delay)
        main += call(PREPARE_HISTORY + 0x180) + call(PREPARE_HISTORY + 0x100)
    main += halfwords(0x6000, HALT)
    low[:len(main)] = main
    readback = "".join(read_block("P0", a, n) for a,n in (
        (0xFF900040, 32), (0xFF900060, 32), (0xFF8000C0, 64), (0xFF800240, 64)))
    activate = ""
    command_init = ""
    uart_input = 0x550000 if serial_bytes else UART_INPUT
    if resident_gate:
        command_init = load("R4", uart_input)
        activate = f"""uart_next:
P0=R4; R0=[P0++]; CC=R7==R0; IF !CC JUMP ready;
R0=[P0++]; R4=P0;
{load("P0", UART_OBJECT+8)} [P0]=R0;
{load("R0", 0xff803c10)} {load("R1", UART_OBJECT)} {load("P0", 0xe9df02)} CALL(P0);
JUMP uart_next;
"""
        if serial_bytes:
            # Execute the native stream decoder, including running status.
            activate = f"""uart_next:
P0=R4; R0=[P0++]; CC=R7==R0; IF !CC JUMP ready;
R1=[P0++]; R4=P0;
{load("R0", UART_OBJECT)} {load("P0", 0xb02e06)} CALL(P0);
JUMP uart_next;
"""
    elif configured and not stock:
        activate = f"""CC=R7<R4(IU); IF CC JUMP ready;
{load("P0", POINTER)} P0=[P0]; CC=P0==0; IF CC JUMP ready;
R0=1; [P0+12]=R0;
"""
    pump = asm(f""".text
[--SP]=RETS; {load("P3", INPUT)} R7=0; {load("R5", blocks)} {load("R4", switch)} {command_init}
next:
{load("P0", 0xFF800000 + OFFSETS[0])}
.rept 16
R0=[P3++]; [P0++]=R0;
.endr
{load("P0", 0xFF800000 + OFFSETS[1])}
.rept 16
R0=[P3++]; [P0++]=R0;
.endr
{activate}
ready: {load("R0", OBJECT)} {load("P1", 0xE9EB4E)} CALL(P1);
{readback}
R7+=1; CC=R7==R5; IF CC JUMP done; JUMP next;
done: RETS=[SP++]; RTS;
""")
    fixtures = []
    if resident_gate:
        uart = [struct.pack("<I4B", block, status, control, val, 0)
                for block, status, control, val in gate_commands]
        if serial_bytes:
            assert INPUT + len(input_bytes) <= uart_input
            uart = [struct.pack("<II", block, value) for block,value,_,_ in gate_commands]
        uart.append(struct.pack("<II", 0xffffffff, 0))
        fixtures.extend(((".uart_commands", uart_input, b"".join(uart)), (".uart_packet", UART_OBJECT, bytes(56 if serial_bytes else 12))))
        fixtures.extend(section for section in stock_queue_fixture() if section[0] not in (".queue", ".table"))
    else:
        prepare = asm((HERE / "dsp_master_history.S").read_text())
        assert len(prepare) < 0x100
        fixtures.append((".setup", PREPARE_HISTORY, prepare))
    inspect_pointer = asm(".text\n" + read_block("P0", POINTER, 4) + "RTS;\n")
    report_result = asm(".text\n[--SP]=R0; P0=SP;\n.rept 4\nR0=B[P0++] (Z); OUTC R0;\n.endr\nSP+=4; RTS;\n")
    return make_elf([(".main", ENTRY, low), (".batch", BATCH, pump), (".input", INPUT, input_bytes),
                     (".report",PREPARE_HISTORY+0x100,inspect_pointer),
                     (".result",PREPARE_HISTORY+0x180,report_result)]
                    + fixtures + [(f".m{k:x}", k, v) for k,v in regions.items()])


def recording_overlay(raw, asm, *, guarded=False):
    """Assemble the six DSP intervals and preserve the original image sum in memory."""
    assert sha256(raw).hexdigest() == DUMP_SHA
    trial = bytearray(raw)
    overlay = bytearray(asm((GATE_ASSEMBLER_FLAG if guarded else "") +
                            (HERE / "dsp_master_runtime.S").read_text()))
    assert len(overlay) >= PATCHES[-1][1]-BASE and not any(overlay[PATCHES[-1][1]-BASE:])
    assert overlay[POINTER-BASE:POINTER-BASE+4] == bytes(4)
    for begin, end in PATCHES:
        offset = begin+SERIAL_BASE
        assert 0x70000 <= offset < offset+end-begin <= 0x71000
        assert raw[offset:offset+end-begin] == extract_region(raw, 2, begin, end-begin)
        trial[offset:offset+end-begin] = overlay[begin-BASE:end-BASE]
    # The assembler reserves a zero data word immediately after a native RTS.
    index = SUM_WORD - BASE
    assert overlay[index-2:index+2] == bytes.fromhex("1000 0000")
    assert factory_word_sum(raw) == 0
    value = struct.pack("<H", -factory_word_sum(trial) & 0xffff)
    overlay[index:index+2] = value
    trial[SUM_WORD+SERIAL_BASE:SUM_WORD+SERIAL_BASE+2] = value
    assert factory_word_sum(trial) == 0
    assert blackfin_boot_candidate(raw, 0) == blackfin_boot_candidate(trial, 0)
    assert raw[:0x70000] == trial[:0x70000] and raw[0x71000:] == trial[0x71000:]
    return bytes(overlay), bytes(trial)


def check_initializers(raw, overlay, asm, sim):
    """Compare all mixtures of already-set and fresh factory initialization flags."""
    begin = 0xE9E79A
    original = extract_region(raw, 2, begin, 0xE9E8C6 - begin)
    # Stop at the first instruction after the candidate's initializer loop.
    next_instruction = asm(".text\nR3.L=0; R3.H=0xff90;\n")[:8]
    start = begin - BASE
    assert overlay[start:0xE9E81A-BASE].count(next_instruction) == 1
    compact = overlay[start:overlay.index(next_instruction, start)]
    states, expected = bytearray(), bytearray()
    for mask in range(8192):
        words = [0xCAFE0000 | mask] * 32
        for index in range(13):
            words[index] = index + 3 if mask & (1 << index) else 0
        states.extend(struct.pack("<32I", *words))
        for index, low in enumerate((0x3BB4, 0x3BC8, *GETTER_LOW)):
            if not words[index]:
                words[index], words[index + 13] = 1, 0xFF800000 + low
        expected.extend(struct.pack("<32I", *words))
    driver = asm(f""".text
{load("SP", STACK)} {load("R6", 0x400000)} {load("R7", 8192)}
again:
P0=R6; {load("P1", 0xFF803D28)}
.rept 32
R0=[P0++]; [P1++]=R0;
.endr
R6=P0; {load("P3", ENTRY+0x100)} {load("P5", begin)} JUMP(P5);
.org 0x100
{load("P0", 0xFF803D28)}
.rept 128
R0=B[P0++] (Z); OUTC R0;
.endr
R7+=-1; CC=R7==0; IF !CC JUMP again;
R0=0; HLT;
""")
    for code, section in ((original, original), (compact, overlay[start:0xE9E81A-BASE])):
        # For the compact loop the constant-pointer table follows the actual
        # code being tested, at its original position inside the overlay.
        excerpt = bytearray(section)
        excerpt[:len(code)+2] = code + halfwords(0x0053)  # JUMP (P3)
        elf = make_elf([(".main", ENTRY, driver), (".states", 0x400000, states),
                        (".excerpt", begin, excerpt),
                        (".getters", 0xFFA0B870, extract_region(raw, 2, 0xFFA0B870, 0x600)),
                        (".first", 0xE9D810, extract_region(raw, 2, 0xE9D810, 20)),
                        (".last", 0xAD5130, extract_region(raw, 2, 0xAD5130, 10))])
        assert run_elf(sim, OPTIONS, elf, len(expected)) == expected
    print("Stock and compact initializers matched all 8192 flag combinations, including untouched neighbors.")


def test(asm, sim):
    raw = DUMP.read_bytes()
    overlay, trial = recording_overlay(raw, asm)
    print(f"One-sector simulation overlay: {sum(a != b for a,b in zip(raw,trial))} byte differences, {sum(b-a for a,b in PATCHES)} bytes covered.")
    check_initializers(raw, overlay, asm, sim)
    image, extended = source(raw)
    for delay, switch, route, fx, configured in [(0, BLOCKS, 0, False, False), (0, 0, 1, True, True),
            (3, 0, 2, True, True), (17, 8, 3, True, True), (64, 20, 3, False, True)]:
        take = banks(delay, switch)
        outputs = []
        for code, data in ((None,take[0]), (overlay,take[1])):
            result = fixture(image, extended, code, asm, data, delay, switch, route, fx, configured=configured)
            outputs.append(run_elf(sim, OPTIONS, result, BLOCKS*192))
        for block in range(BLOCKS):
            old, new = [struct.unpack_from("<48I", output, block*192) for output in outputs]
            assert new[:32] == old[:32], (delay, switch, block, "mix/master/SPORT0",old[:16],new[:16])
            assert new[33::2] == old[33::2], (delay, switch, block, "SPORT1 secondary")
            expected = tuple(x & 0xffffff00 for x in old[8:16]) if block >= switch else old[32::2]
            assert new[32::2] == expected, (delay, switch, block, "recording",expected,new[32::2])
        if switch < BLOCKS:
            assert outputs[0] != outputs[1], "the selected return must change when recording"
        print(f"delay={delay:2}, activation block={switch:2}, route={route}, tremolo={fx}: stock local and expected recording matched.")
        if delay == 17:
            wrong = fixture(image, extended, overlay, asm, take[1], delay-1, switch, route, fx, configured=True)
            wrong_output = run_elf(sim, OPTIONS, wrong, BLOCKS*192)
            assert all(wrong_output[n*192:n*192+64] == outputs[0][n*192:n*192+64] for n in range(switch))
            assert any(wrong_output[n*192:n*192+64] != outputs[0][n*192:n*192+64] for n in range(switch, BLOCKS))
            print("Negative control: one frame too little history changes local audio after activation.")
            for configured_delay, reserved, expected_pointer in (
                    (17, 0, 0xE00028), (17, 256, 0xE00130), (17, 0x7FF70, 0), (65, 0, 0)):
                # A failed prepare receives factory dry audio from the peer and
                # must preserve every local and return slot, even at the scheduled block.
                wire = take[1] if expected_pointer else take[0]
                unit = fixture(image, extended, overlay, asm, wire, configured_delay, switch, route, fx,
                               configured=True, preallocate=reserved, report_pointer=True)
                result = run_elf(sim, OPTIONS, unit, BLOCKS*192 + 12)
                assert result[:-12] == outputs[1 if expected_pointer else 0]
                assert struct.unpack("<3I", result[-12:]) == (expected_pointer, 0, expected_pointer)
            print("Factory heap, moved allocation, exhaustion, invalid delay and duplicate preparation passed.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sim", required=True)
    p.add_argument("--assembler", required=True)
    p.add_argument("--objcopy", required=True)
    args = p.parse_args()
    with TemporaryDirectory(prefix="kdj-master-runtime-") as tmp:
        def asm(source):
            return assemble(source, args.assembler, args.objcopy, Path(tmp))
        test(asm, args.sim)
