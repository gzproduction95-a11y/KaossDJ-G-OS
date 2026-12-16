"""Exercise a proposed gain side channel in the 48 kHz capture model, without hardware."""

import argparse
from hashlib import sha256
from math import sin, tau
from pathlib import Path
from struct import pack, unpack, unpack_from
from subprocess import run
from tempfile import TemporaryDirectory

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R7, UC_ARM_REG_R10

from check_dma_capture import DMA_BANKS, ISR, dma_fixture, ssi_words
from check_integrated import (DMA_CHANNEL_ENABLE, EP3_CSR, USB_SOF, USB_TX_DMA, USB_TX_FIFO,
                              board_ready, controller_packets, request, test_control_table)
from check_master_return import trace_control_update
from check_recording import GAIN, INPUT, MODE, OUTPUT, STATE, VSB_SHA, call, read
from check_usb_timing import prepare_capture
from firmware_layout import APP_ADDRESS, FLASH_CALLBACK, MASTER_GAIN_ARMED_CALLBACK, build_application

CALLBACK_SLOT = STATE + 0x24
BASELINE_SHA = "f2833d0e729d171778941f3dbf854698bba581e3932aa42177295068455c3405"
PROFILE = dict(master_return=True, capture_before_gain=True, capture_ssi0=True, capture_48khz=True)


def check_layout_and_modes(stock):
    baseline_vsb = Path(__file__).with_name("KaossDJ_1.06_Standalone_SSI0_48k_DIAGNOSTIC.vsb").read_bytes()
    assert sha256(baseline_vsb).hexdigest() == BASELINE_SHA
    baseline = build_application(stock, **PROFILE)
    assert baseline == baseline_vsb[256:]
    candidate = build_application(stock, **PROFILE, master_gain_bridge=True)
    changed = [APP_ADDRESS + i for i, (a, b) in enumerate(zip(baseline, candidate)) if a != b]
    allowed = ((0x500e, 0x5010), (0x7366, 0x736a), (0x8074, 0x807a),
               (0xe944, 0xea0c), (FLASH_CALLBACK, 0x10000))
    assert all(any(start <= p < end for start, end in allowed) for p in changed)
    test_control_table(stock, candidate)
    for caller in ((0x74be, 0x74d0, UC_ARM_REG_R4), (0x7acc, 0x7b0a, UC_ARM_REG_R5)):
        for mode, audio_return in ((0, 0), (1, 0), (1, 1)):
            assert trace_control_update(candidate, caller, mode, audio_return) == (
                trace_control_update(baseline, caller, mode, audio_return))
    stock_pipe = prepare_capture(stock, stock, controller=True)
    pipe = prepare_capture(stock, candidate, controller=True)
    assert controller_packets(pipe) == controller_packets(stock_pipe)
    for factory_select, callback in ((1, FLASH_CALLBACK), (0, 0x80f0)):
        cpu = pipe.cpu
        cpu.mem_write(CALLBACK_SLOT, pack("<I", MASTER_GAIN_ARMED_CALLBACK | 1))
        cpu.reg_write(UC_ARM_REG_R7, CALLBACK_SLOT)
        cpu.reg_write(UC_ARM_REG_R10, factory_select)
        cpu.emu_start(0x835f, 0x836e, count=12)
        assert read(cpu, CALLBACK_SLOT, 4) == pack("<I", callback | 1)
        cpu.mem_write(MODE, bytes([int(not factory_select)]))
        board_ready(pipe, 0x7f if factory_select else 0)
        assert read(cpu, CALLBACK_SLOT, 4) == pack("<I", callback | 1)
    print(f"{len(changed)} changed application bytes versus the packaged, hardware-tested 48 kHz baseline.")
    print("Native startup selects unarmed or Controller, table/UART preserved; four Controller USB packets match stock.")
    return candidate


def runtime_master(sim, assembler, objcopy):
    """Actual DSP runtime addresses and both stock and candidate local output, one modeled lane."""
    from check_dsp_master_runtime import (BLOCKS, DUMP, OPTIONS, assemble, banks, fixture,
                                          recording_overlay, run_elf, source)
    raw = DUMP.read_bytes()
    delay, switch, route = 17, 8, 3
    old, trial = banks(delay, switch)
    factory, extension = source(raw)
    with TemporaryDirectory(prefix="kaoss-both-audio-cores-") as tmp:
        def asm(text):
            return assemble(text, assembler, objcopy, Path(tmp))
        overlay, _ = recording_overlay(raw, asm)
        outputs = []
        for code, serial in ((None, old), (overlay, trial)):
            elf = fixture(factory, extension, code, asm, serial, delay, switch, route, True, configured=True)
            outputs.append(run_elf(sim, OPTIONS, elf, BLOCKS * 192))
    master_blocks = []
    for block in range(BLOCKS):
        before, after = (unpack_from("<48i", output, block*192) for output in outputs)
        assert before[:32] == after[:32] and before[33::2] == after[33::2]
        if block >= switch:
            assert after[32::2] == tuple(v & ~255 for v in before[8:16])
            master_blocks.append(tuple(v >> 8 for v in after[32::2]))
    assert len(master_blocks) >= 12 and len(master_blocks) % 12 == 0
    assert len({v for block in master_blocks for v in block}) > 8
    return master_blocks


def decode_tx(bank):
    """Return signed 28-bit PCM after checking both halfword tags on both channels."""
    words = unpack("<16H", bank)
    samples = []
    for n in range(8):
        high, low = words[2 * n:2 * n + 2]
        side = n % 2
        assert high >> 14 == side and low >> 14 == 2 + side
        value = ((high & 0x3fff) << 14) | (low & 0x3fff)
        samples.append(value - (1 << 28) if value & (1 << 27) else value)
    return samples


def reconstruct_tx(sample, gain):
    # The ADC supplies 24 significant bits. Original TM4C code uses float32
    # multiply, float32 times 2**-13, then saturating truncation to int32.
    product = unpack("<f", pack("<f", (sample << 8) * gain))[0]
    pcm = min(0x7fffffff, max(-0x80000000, int(product / 8192)))
    return pcm >> 4


def samples_for_block(block):
    a, b, mixed = [], [], []
    for frame in range(4 * block, 4 * block + 4):
        left = round(0x580000 * sin(tau * 750 * frame / 48000))
        right = round(0x680000 * sin(tau * 1750 * frame / 48000))
        a.extend((left, -left // 2))
        b.extend((-right // 2, right))
        # Unique signed stereo fixture for the USB tap. Its source is modeled.
        mixed.extend((-0x345678 + frame * 11, 0x456789 - frame * 13))
    return a, b, mixed


def dsp_fixture(assembler, objcopy):
    from check_dsp_mix import DUMP, DUMP_SHA, OBJECT, REGIONS, constant, extract_region
    src = Path(__file__).with_name("dsp_master_copy.S")
    with TemporaryDirectory(prefix="kaoss-native-copy-") as tmp:
        obj = Path(tmp) / "copy.o"
        code = Path(tmp) / "copy.bin"
        run([assembler, "-o", obj, src], check=True)
        run([objcopy, "-O", "binary", "-j", ".text", obj, code], check=True)
        tap = constant(0, OBJECT) + code.read_bytes()
    image = DUMP.read_bytes()
    assert sha256(image).hexdigest() == DUMP_SHA
    regions = {start: extract_region(image, 2, start, length) for start, length in REGIONS}
    return regions, tap


def render_dsp_blocks(sim, regions, tap):
    from check_dsp_mix import SIM_OPTIONS, execute
    blocks = []
    for block in range(48):
        a, b, _ = samples_for_block(block)
        route = (block // 4) % 4
        master = (0, 64, 127)[block // 16]
        # Feed four low-level stereo frames at the native post-deck input boundary.
        # Cycle through A alone, B alone and both. The two tones have a common
        # 192-frame period. Alternate bypass comparisons and real tremolo calls.
        deck_a = tuple(0 if block % 3 == 1 else (s >> 6) << 8 for s in a)
        deck_b = tuple(0 if block % 3 == 0 else (s >> 6) << 8 for s in b)
        args = (sim, SIM_OPTIONS, regions, deck_a, deck_b, route, master, False)
        phase = (None, 0x10000000, None, 0xe0000000)[block % 4]
        before = execute(*args, tremolo_phase=phase)
        copied = execute(*args, after_master=tap, tremolo_phase=phase)
        pre, post, tx0, tx1, gains = before
        other_pre, other_post, other_tx0, other_tx1, other_gains = copied
        assert (pre, post, tx0, gains) == (other_pre, other_post, other_tx0, other_gains)
        assert tx1[1::2] == other_tx1[1::2] and tx0[1::2] == post
        assert tuple(s & ~255 for s in post) == tuple(other_tx1[::2])
        block_pcm = [s >> 8 for s in other_tx1[::2]]
        assert any(block_pcm) == bool(master)
        blocks.append(block_pcm)
    print("Blackfin: unmodified post-Master samples copied to SPORT1 primary,")
    print("48 four-frame fixtures (24 with factory St Tremolo); both stock secondary outputs preserved.")
    return blocks


def validate(stock, master_blocks=None, blackfin_tools=None, *, count=12 * 48, armed=True):
    application = build_application(stock, **PROFILE, master_gain_bridge=True)
    pipe = prepare_capture(stock, application, capture_48khz=True)
    cpu = pipe.cpu
    stock_cpu, completed, _ = dma_fixture(stock, None)
    mode_api, mode_entry = 0x01000600, 0x01000700
    cpu.mem_write(0x01000054, pack("<I", mode_api))
    cpu.mem_write(mode_api + 0x40, pack("<I", mode_entry | 1))
    cpu.mem_write(mode_entry, b"\x70\x47")

    def dma_state(machine, *_):
        channel = machine.reg_read(UC_ARM_REG_R0)
        machine.reg_write(UC_ARM_REG_R0, 0 if channel in completed else 3)

    cpu.hook_add(UC_HOOK_CODE, dma_state, begin=mode_entry, end=mode_entry)
    probe = pack("<16i", *(123456 * i - 765432 for i in range(16)))
    assert pipe.transfer(request(1, 11, 0, 1)) == b""
    for mode, entry in ((0, FLASH_CALLBACK), (1, FLASH_CALLBACK), (1, MASTER_GAIN_ARMED_CALLBACK)):
        cpu.mem_write(MODE, bytes([mode]))
        cpu.mem_write(CALLBACK_SLOT, pack("<I", entry | 1))
        for machine in (stock_cpu, cpu):
            machine.mem_write(GAIN + 2, pack("<hh", 8192, 6001))
            machine.mem_write(INPUT, probe)
        call(stock_cpu, 0x8100)
        pipe.service(entry)
        assert read(cpu, OUTPUT, 64) == read(stock_cpu, OUTPUT, 64)
    cpu.mem_write(MODE, bytes([0]))
    entry = MASTER_GAIN_ARMED_CALLBACK if armed else FLASH_CALLBACK
    cpu.mem_write(CALLBACK_SLOT, pack("<I", entry | 1))  # DSP agreement is supplied only by this test.
    for machine in (stock_cpu, cpu):
        machine.mem_write(INPUT, probe)
    if armed:
        for frame in range(4):
            stock_cpu.mem_write(INPUT + frame * 16, pack("<2I", 0x200000, 0x200000))
    call(stock_cpu, 0x8100)
    pipe.service(entry)  # Local SSI must keep its agreed meaning while the host has stopped recording.
    assert read(cpu, OUTPUT, 64) == read(stock_cpu, OUTPUT, 64)
    assert pipe.transfer(request(1, 11, 1, 1)) == b""
    expected_usb = bytearray()
    actual_usb = bytearray()
    previous_a, previous_gain = [], 0
    reconstruction_inputs, expected_24bit, other_deck = [], [], []
    gains = (0, 1, 47, 257, 4096, 8191, 8192, 8193, 16001, 32767, -1, -32768)
    # Alternate primary/secondary banks. The original ISR packs the previous
    # block before it calculates the current block's gain.
    assert count > 0 and count % 12 == 0
    for block in range(count):
        channel, rx2, rx0, tx0, tx2 = DMA_BANKS[block % 2]
        a, b, mixed = samples_for_block(block)
        if master_blocks:
            mixed = master_blocks[block % len(master_blocks)]
        gain = gains[block % len(gains)]
        gain_b = gains[(block + 5) % len(gains)]
        completed.clear()
        completed.add(channel)
        for machine, rx_a in ((stock_cpu, a), (cpu, mixed if armed else a)):
            machine.mem_write(GAIN + 2, pack("<hh", gain, gain_b))
            machine.mem_write(STATE + rx2, ssi_words(rx_a))
            machine.mem_write(STATE + rx0, ssi_words(b))
        call(stock_cpu, ISR)
        pipe.service(ISR)
        if previous_a:
            returned = decode_tx(read(cpu, STATE + tx0, 32))
            original = decode_tx(read(stock_cpu, STATE + tx0, 32))
            if armed:
                assert returned == [previous_gain << 4] * 8
                restored = [reconstruct_tx(s, g >> 4) for s, g in zip(previous_a, returned)]
            else:
                restored = returned
            assert restored == original, block
            if blackfin_tools:
                reconstruction_inputs.extend((s, g >> 4) for s, g in zip(previous_a, returned))
                expected_24bit.extend(word >> 4 for word in original)
                other_deck.extend(word >> 4 for word in decode_tx(read(stock_cpu, STATE + tx2, 32)))
            assert read(cpu, STATE + tx2, 32) == read(stock_cpu, STATE + tx2, 32), block
        previous_a, previous_gain = a, gain
        expected_usb.extend(b"".join(s.to_bytes(3, "little", signed=True) for s in (mixed if armed else b)))
        if (block + 1) % 12 == 0:
            pipe.registers[EP3_CSR] &= ~1
            cpu.mem_write(DMA_CHANNEL_ENABLE, bytes(4))
            pipe.interrupt(bus_status=USB_SOF)
            assert int.from_bytes(read(cpu, DMA_CHANNEL_ENABLE, 4), "little") & (1 << 28)
            source, destination, control = unpack("<III", read(cpu, USB_TX_DMA, 12))
            length = ((control >> 4) & 0x3ff) + 1
            assert destination == USB_TX_FIFO and length == 48 * 6
            actual_usb.extend(read(cpu, source - length + 1, length))
            pipe.service(0x8ac4)
    assert actual_usb == expected_usb
    local_pairs = None
    if blackfin_tools:
        from check_dsp_gain_reconstruction import run_dsp
        sim, assembler, objcopy = blackfin_tools
        reconstructed, _ = run_dsp(assembler, objcopy, sim, reconstruction_inputs)
        assert reconstructed == expected_24bit
        local_pairs = expected_24bit, reconstructed, other_deck
        print(f"Blackfin reconstructed {len(reconstructed)} original local 24-bit samples using returned gains.")
    print(f"USB: {count // 12} consecutive packets, {len(actual_usb) // 6} stereo frames matched the supplied signal.")
    print(f"Local: {count - 1} previous blocks, A and B matched the expected stock samples on both TX banks.")
    print("12 supplied gain values, changed every four frames; MCU executed original gain and wire packing.")
    print(f"3 inactive-mode checks kept local PCM identical. Real callback {entry:#06x}, agreement supplied: {armed}.")
    print("Modeled: board wiring and delay, SSI/USB peripherals.")
    if master_blocks:
        print(f"USB source: {len(master_blocks)} native Blackfin blocks; the two CPUs do not share a simulated clock.")
    else:
        print("USB source: synthetic transport fixture.")
    return local_pairs


def render_continuous(sim, regions, tap, local_pairs):
    """Compare local sound over time and return the continuous proposed USB lane."""
    from check_dsp_mix import SIM_OPTIONS, continuous_mix
    count = 96
    original_a, restored_a, b = local_pairs
    # Same fixed attenuation for headroom at the post-deck test boundary.
    original_a, restored_a, b = [tuple((s >> 5) << 8 for s in pair[:8 * count])
                                 for pair in (original_a, restored_a, b)]
    masters = [127] * 16 + [0] * 64 + [127] * 16
    normal = continuous_mix(sim, SIM_OPTIONS, regions, original_a, b, masters)
    candidate = continuous_mix(sim, SIM_OPTIONS, regions, restored_a, b, masters, after_master=tap)
    assert normal.post == candidate.post == candidate.sport0
    assert normal.pre == candidate.pre and normal.phases == candidate.phases
    assert tuple(s & ~255 for s in normal.post) == candidate.sport1_primary
    assert normal.sport1_primary != candidate.sport1_primary
    wrong_a = restored_a[2:] + restored_a[:2]  # Deliberate one-stereo-frame timing error.
    wrong = continuous_mix(sim, SIM_OPTIONS, regions, wrong_a, b, masters)
    assert wrong.post != normal.post
    print("96 continuous mixed and wet blocks: stock and reconstructed decks gave identical local Master;")
    print("a one-frame alignment error changed local output. Tremolo and Master retained their state.")
    pcm = tuple(s >> 8 for s in candidate.sport1_primary)
    return [pcm[i:i + 8] for i in range(0, len(pcm), 8)]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blackfin-tools", nargs=3, metavar=("SIM", "AS", "OBJCOPY"),
                        help="execute native Master, copy its return lane, then test those samples over USB")
    args = parser.parse_args()
    path = Path(__file__).resolve().parents[1] / "official" / "KaossDJ_v0106.vsb"
    image = path.read_bytes()
    assert sha256(image).hexdigest() == VSB_SHA
    check_layout_and_modes(image[256:])
    validate(image[256:], count=48, armed=False)
    if args.blackfin_tools:
        sim, assembler, objcopy = args.blackfin_tools
        regions, tap = dsp_fixture(assembler, objcopy)
        blocks = render_dsp_blocks(sim, regions, tap)
        local_pairs = validate(image[256:], blocks, args.blackfin_tools)
        continuous = render_continuous(sim, regions, tap, local_pairs)
        validate(image[256:], continuous, count=len(continuous))
        runtime = runtime_master(*args.blackfin_tools)
        validate(image[256:], runtime, count=len(runtime))
        print("Actual DSP and TM4C application placements: all post-switch Master samples matched USB.")
    else:
        validate(image[256:])
