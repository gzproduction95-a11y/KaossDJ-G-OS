"""Run the Standalone DSP callback with a separately authorized gain return, offline."""
import argparse
from hashlib import sha256
from pathlib import Path
from struct import pack, pack_into, unpack, unpack_from
from tempfile import TemporaryDirectory

from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3

from check_automatic_master import tagged_pair, verify
from check_dma_capture import DMA_BANKS, ISR, dma_fixture
from check_dsp_background_layout import (FACTORY_HEAP, FACTORY_HEAP_WORD, HEAP_LENGTH, REQUEST_CALL,
                                        SEALED_WINDOW, SENDER_WINDOW, repack_records)
from check_dsp_gain_reconstruction import reference
from check_dsp_master_runtime import (BLOCKS, DUMP, GATE_ASSEMBLER_FLAG, HERE, OPTIONS,
                                      RESIDENT_GATE, RESIDENT_HISTORY, SERIAL_BASE, SUM_WORD, UART_REPLY_BYTES,
                                      banks, fixture, recording_overlay, source)
from check_dsp_mix import run_elf
from check_dsp_trace_layout import header, loaded_ranges
from check_dsp_trace_observer import SITE, assemble, direct_call
from check_master_gain_bridge import decode_tx, validate
from check_master_stage_loader import check_loader
from check_recording import GAIN, INPUT, MODE, OUTPUT, RAM, STATE, VSB_SHA, assemble as arm_assemble, call, read
from check_return_mode_matrix import AudioLink, UART_BASE, UART_QUEUE, UART_VECTOR
from check_trace_uart_mailbox import CODE, MAILBOX, SimulatedReceiver
from extract_dsp_region import extract_region
from inspect_spi_dump import factory_word_sum

STOCK = Path(__file__).resolve().parents[1] / "official/KaossDJ_v0106.vsb"
ARM_TAGGER = RAM + 0x6600  # Emulator RAM only.
ARM_ACK = RAM + 0x6680
ARM_ACK_BUFFER = RAM + 0x6800
SESSION = 0xe7fc00
SESSION_STATE = 0xe7fdd0
AUTO_CONTROL, AUTO_STATE, AUTO_SOLVER = 0xe7f800, 0xe7f980, 0xe7fa00
AUTO_CONTROL_WINDOW, AUTO_SOLVER_WINDOW = (0x1a000, 0x1afcc), (0x13008, 0x13ff8)
AUTO_PILOT, AUTO_PILOT_WINDOW = 0xe7f600, (0x12020, 0x12ff4)
SESSION_VERSION = 0x4d
SESSION_BEGIN, SESSION_DIGIT, SESSION_END, SESSION_POLL = range(0x72, 0x76)
INITIAL_GAIN = 6001
STOP_GAIN = -5678
FRAMES_PER_BLOCK = 4
BANK_BYTES = 64
BLOCK_BYTES = 2 * BANK_BYTES
RESULT_BYTES = 192


def resident_image(factory, asm, *, rearm=False, autocal=False, diagnostics=False, cross_return=False, probe=False, stream_marker_fixture=False, release_framer=False, pre_master=False):
    """Validate an in-memory DSP flash layout with native addresses and fixed boot boundaries."""
    assert not autocal or rearm
    stock_controls = unpack("<31H", extract_region(factory, 2, 0xe90584, 62))
    assert not set(stock_controls).intersection(range(SESSION_BEGIN, SESSION_POLL+1))
    flags = ".set MASTER_REARM,1\n" if rearm else ""
    if autocal:
        flags += f".set MASTER_AUTOCAL,1\n.set MASTER_AUTO_HELPER_LO,{AUTO_CONTROL & 65535}\n"

    if cross_return:
        assert diagnostics
        flags += ".set MASTER_CROSS_RETURN,1\n"
    if stream_marker_fixture:
        assert probe and not release_framer
        flags += ".set MASTER_STREAM_MARKER,1\n.set MASTER_FRAMER_LO,0\n"
    if release_framer:
        assert cross_return and not probe
        flags += (".set MASTER_STREAM_MARKER,1\n.set MASTER_FRAMER_LO,0xf6e8\n"
                  ".set MASTER_RELEASE_FRAMER,1\n.set MASTER_EARLY_DRY,1\n")
    if probe:
        assert cross_return
        flags += ".set R6_PROBE,1\n"
    if diagnostics:
        assert autocal and rearm
        flags += ".set R4_STATUS,1\n.set R4_REPLY_LO,0xfd5a\n"

    if pre_master:
        assert release_framer
        flags += ".set MASTER_PRE_VOLUME,1\n"

    def build(text):
        return asm(flags + text)

    _, overlay = recording_overlay(factory, build, guarded=True)
    setup = build(GATE_ASSEMBLER_FLAG + (HERE / "dsp_master_history.S").read_text())
    gate = build((HERE / "dsp_master_block_gate.S").read_text())
    command = build((HERE / "dsp_master_session.S").read_text())
    rollback = build((HERE / "dsp_master_rollback.S").read_text())
    rollback_offset = 0x9c if rearm else 0x80
    gate_address = RESIDENT_GATE + (8 if rearm else 0)
    gap = gate_address - RESIDENT_HISTORY
    assert len(setup) <= rollback_offset and rollback_offset+len(rollback) <= gap, (len(setup), len(rollback), gap)
    state = SESSION_STATE + (4 if rearm else 0)
    assert len(command) <= state - SESSION, len(command)
    programs = (
        (SEALED_WINDOW, RESIDENT_HISTORY, 0xe80000,
         (setup.ljust(rollback_offset, b"\0")+rollback).ljust(gap, b"\0") + gate),
        (SENDER_WINDOW, SESSION, RESIDENT_HISTORY, command.ljust(state-SESSION+24, b"\0")),
    )
    heap_floor = SESSION
    if autocal:
        solver = build((HERE / "dsp_master_calibrate.S").read_text())
        sampler = build((HERE / "dsp_master_calibration_rx.S").read_text())
        pilot = build((HERE / "dsp_master_pilot.S").read_text())
        helper = build(
            f".set MASTER_AUTO_STATE_LO,{AUTO_STATE & 65535}\n"
            f".set MASTER_AUTO_SOLVER_LO,{AUTO_SOLVER & 65535}\n"
            f".set MASTER_AUTO_SAMPLER_LO,{(AUTO_SOLVER + len(solver)) & 65535}\n"
            f".set MASTER_AUTO_PILOT_LO,{AUTO_PILOT & 65535}\n"
            + (HERE / "dsp_master_autocal.S").read_text()
        )
        assert len(helper) <= AUTO_STATE - AUTO_CONTROL and len(solver) % 4 == 0
        if diagnostics:
            assert len(pilot)==232 and len(solver+sampler)==404
            assert command[0x15a:0x162]==bytes.fromhex("67014401466f4e32")
            assert command[0x1c8:0x1ca]==pack("<H",0x3000-(0xfdc8-0xfb94)//2)
            if probe:
                pilot+=build(".set R6_ENCODE,0xe7fd5a\n"+(HERE/'dsp_r6_probe.S').read_text())
            elif release_framer:
                pilot+=build((HERE/'dsp_marker_framer.S').read_text())
            else:
                pilot+=build((HERE/'dsp_r4_residual.S').read_text())
            sampler+=build((HERE/'dsp_r4_status.S').read_text())
            assert len(helper)<=384
            helper=helper.ljust(384+36,b'\0')
        programs += (
            (AUTO_PILOT_WINDOW, AUTO_PILOT, AUTO_CONTROL, pilot),
            (AUTO_CONTROL_WINDOW, AUTO_CONTROL, AUTO_SOLVER, helper.ljust(AUTO_STATE-AUTO_CONTROL+24, b"\0")),
            (AUTO_SOLVER_WINDOW, AUTO_SOLVER, SESSION, solver+sampler),
        )
        heap_floor = AUTO_PILOT
    heap = pack("<I", heap_floor - 0xe00000 - 1)
    image = bytearray(overlay)
    additions = {}
    for (start, end), address, limit, program in programs:
        repacked = repack_records(overlay, start, end)
        room = end - start - len(repacked) - 16
        assert len(program) <= room <= limit-address
        code = program.ljust(room, b"\0")
        image[start:end] = repacked + header(1, address, room) + code
        additions[address] = code
    assert overlay[FACTORY_HEAP_WORD:FACTORY_HEAP_WORD+4] == pack("<I", FACTORY_HEAP)
    image[FACTORY_HEAP_WORD:FACTORY_HEAP_WORD+4] = heap
    edits = {HEAP_LENGTH: heap}
    audio_entry = AUTO_CONTROL + 4 if autocal else gate_address
    for site, old, new in ((SITE, 0xe9e792, audio_entry), (REQUEST_CALL, 0xe9db74, SESSION)):
        at = site + SERIAL_BASE
        assert overlay[at:at+4] == direct_call(site, old)
        image[at:at+4] = edits[site] = direct_call(site, new)
    checksum_at = SUM_WORD + SERIAL_BASE
    image[checksum_at:checksum_at+2] = bytes(2)
    checksum = pack("<H", -factory_word_sum(image) & 0xffff)
    image[checksum_at:checksum_at+2] = checksum
    edits[SUM_WORD] = checksum

    before, ranges = loaded_ranges(overlay)
    after, new_ranges = loaded_ranges(image)
    assert before["entries"] == after["entries"] and before["end_exclusive"] == after["end_exclusive"]
    assert new_ranges == sorted(ranges + [(addr, addr+len(code)) for addr, code in additions.items()])
    for address, code in additions.items():
        assert extract_region(image, 2, address, len(code)) == code
    assert factory_word_sum(image) == 0
    for begin, end in ranges:
        expected = bytearray(extract_region(overlay, 2, begin, end-begin))
        for address, data in edits.items():
            if begin <= address < end:
                expected[address-begin:address+len(data)-begin] = data
        assert extract_region(image, 2, begin, end-begin) == expected
    changed_sectors = {i // 4096 * 4096 for i, (old, new) in enumerate(zip(factory, image)) if old != new}
    expected_sectors = {0x1c000, 0x1f000, 0x55000, 0x6f000, 0x70000}
    if autocal:
        expected_sectors |= {start & ~4095 for start, _ in (AUTO_PILOT_WINDOW, AUTO_CONTROL_WINDOW, AUTO_SOLVER_WINDOW)}
    assert changed_sectors == expected_sectors, changed_sectors
    print(f"DSP layout: {len(setup)} setup, {len(gate)} gate, {len(command)} command bytes; "
          "boot boundaries unchanged; "
          f"{len(changed_sectors)} altered flash sectors in memory.")
    return bytes(image), {address: len(code) for address, code in additions.items()}


def session_frame(token, gain, delay):
    digits = [token >> shift & 127 for shift in range(0, 32, 7)]
    digits.extend((gain & 127, gain >> 7 & 127, gain >> 14 & 3, delay))
    checksum = SESSION_VERSION
    for digit in digits:
        checksum = ((checksum << 1 | checksum >> 6) & 127) ^ digit
    return [(0xb6, SESSION_BEGIN, SESSION_VERSION), *((0xb6, SESSION_DIGIT, digit) for digit in digits),
            (0xb6, SESSION_END, checksum)]


def native_session_frame(stock, token, gain, delay):
    link = AudioLink(stock)
    cpu = link.cpu
    cpu.mem_write(CODE, arm_assemble("master_session_tx.S", (f"SESSION_CONTEXT={MAILBOX:#x}",)))
    cpu.mem_write(GAIN+2, pack("<h", gain))
    link.uart_credit = 1

    def send(seed, level, frames, mode=0):
        cpu.mem_write(MODE, bytes((mode,)))
        for reg, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2), (seed, level, frames)):
            cpu.reg_write(reg, value & 0xffffffff)
        link.pipe.service(CODE)
        return cpu.reg_read(UC_ARM_REG_R0)

    for args in ((0, gain, delay), (0xffffffff, gain, delay), (token, 32768, delay),
                 (token, -32769, delay), (token, gain, 65), (token, gain, delay, 1)):
        assert send(*args) == 0 and not link.wire
    assert send(token, gain, delay) == 1
    assert link.wire == b"\xb6"
    assert send(token+1, gain, delay) == 0
    link.uart_credit = None
    for reg, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2), (UART_BASE, UART_VECTOR, UART_QUEUE)):
        cpu.reg_write(reg, value)
    link.pipe.service(0xc7b6)
    frame = [tuple(link.wire[i:i+3]) for i in range(0, len(link.wire), 3)]
    assert frame == session_frame(token, gain, delay)
    return frame


def write_return(data, block, samples):
    for index, sample in enumerate(samples):
        pack_into("<i", data, block*BLOCK_BYTES + BANK_BYTES + 8*index, sample << 8)


def signed_pcm(value):
    return value - (1 << 24) if value >= (1 << 23) else value


def native_transport(stock):
    cpu, completed, _ = dma_fixture(stock, None)
    cpu.mem_write(ARM_TAGGER, arm_assemble("master_gain_tag.S"))

    def transmit(gain, token, block, *, dry_collision=False):
        expected = tuple(sample for value in token.to_bytes(4, "big") for sample in tagged_pair(gain, value))
        raw_a = expected if dry_collision else (8192,) * 8
        pcm = [val for i in range(0, 8, 2) for val in (*raw_a[i:i+2], 0x123456, -0x234567)]
        cpu.mem_write(INPUT, pack("<16i", *(sample << 8 for sample in pcm)))
        cpu.mem_write(GAIN+2, pack("<hh", 8192 if dry_collision else gain, 8192))
        call(cpu, 0x8100)
        original = unpack_from("<16i", read(cpu, OUTPUT, 64))
        cpu.reg_write(UC_ARM_REG_R0, OUTPUT)
        cpu.reg_write(UC_ARM_REG_R1, 0 if dry_collision else token)
        call(cpu, ARM_TAGGER)
        tagged = unpack_from("<16i", read(cpu, OUTPUT, 64))
        assert all(a == b if i % 4 != 1 else (a & 255) == (b & 255)
                   for i, (a, b) in enumerate(zip(original, tagged)))
        if dry_collision or token == 0:
            assert original == tagged
        channel, _, _, tx_a, tx_b = DMA_BANKS[block % len(DMA_BANKS)]
        completed.clear()
        completed.add(channel)
        call(cpu, ISR)
        assert decode_tx(read(cpu, STATE+tx_b, 32)) == [0x123456 << 4, -0x234567 << 4] * 4
        wire_a = tuple(word >> 4 for word in decode_tx(read(cpu, STATE+tx_a, 32)))
        # Only the 24-bit PCM travels to the selected DSP DMA words in this model.
        assert wire_a == (expected if token or dry_collision else (gain,) * 8)
        return wire_a

    return transmit


def check_acknowledgements(stock, seed, responses):
    cpu, _, _ = dma_fixture(stock, None)
    cpu.mem_write(ARM_ACK, arm_assemble("master_session_ack.S"))

    def accept(data, token, previous):
        cpu.mem_write(ARM_ACK_BUFFER, data)
        for reg, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3),
                              (ARM_ACK_BUFFER, len(data), token, previous)):
            cpu.reg_write(reg, value)
        call(cpu, ARM_ACK)
        return cpu.reg_read(UC_ARM_REG_R0)

    phase = 0
    assert len(responses) == 3
    for expected, reply in zip((2, 3, 7), responses):
        for index in range(len(reply)):
            for bit in range(8):
                damaged = reply[:index] + bytes((reply[index] ^ (1 << bit),)) + reply[index+1:]
                assert accept(damaged, seed, phase) == 0, (expected, index, bit)
        assert accept(reply, seed+1, phase) == 0
        assert accept(reply[:-1], seed, phase) == 0
        phase = accept(reply, seed, phase)
        assert phase == expected
        assert accept(reply, seed, phase) == expected
    assert accept(responses[0], seed, phase) == 0
    assert accept(responses[1], seed, 0) == 0
    assert accept(responses[2], seed, 2) == 0
    print("Three native DSP FIFO replies accepted by ARM; 576 single-bit errors and stale/incomplete replies rejected.")

    wrapper = arm_assemble("master_session_rx.S", (f"SESSION_CONTEXT={MAILBOX:#x}",))
    vanilla = SimulatedReceiver(stock)
    receiver = SimulatedReceiver(stock, wrapper)
    controller = SimulatedReceiver(stock, wrapper, mode=1)
    for device in (receiver, controller):
        device.cpu.mem_write(MAILBOX, pack("<I", seed))
    previous = 0
    for expected, reply in zip((2, 3, 7), responses):
        for part, phase_after in ((reply[:11], previous), (b"\xf8\xfe" + reply, expected)):
            for device in (receiver, vanilla, controller):
                device.feed(part)
            assert unpack("<I", read(receiver.cpu, MAILBOX+4, 4))[0] == phase_after
            assert read(controller.cpu, MAILBOX+4, 4) == bytes(4)
            assert receiver.parsed == vanilla.parsed == controller.parsed
        previous = expected
    print("Stock MCU UART IRQ and parser accepted replies split across reads, with unrelated MIDI intact.")


def reconstruction(data, block, delay, gain):
    samples = []
    for frame in range(FRAMES_PER_BLOCK):
        delayed = block*FRAMES_PER_BLOCK + frame - delay
        if delayed < 0:
            samples.extend((0, 0))
        else:
            old_block, old_frame = divmod(delayed, FRAMES_PER_BLOCK)
            start = old_block*BLOCK_BYTES + BANK_BYTES + old_frame*16 + 4
            samples.extend(reference(unpack_from("<i", data, start+ch*8)[0] >> 8, gain) for ch in (0, 1))
    return samples


def check(sim, asm, stock_regions, guarded_regions, delay, commands, reconstruct_at, stimulus, accepted, transmit,
          *, rollback=None, reopen=None, reconstruct_on_accept=False, adc_frames=None, blocks=BLOCKS,
          constant_gain=None, pilot_rx=None, master=127, tremolo=True, cross_return=False, marker_shift=0, pre_master=False):
    stock, wire = banks(delay, blocks, adc_frames=adc_frames, count=blocks, constant_gain=constant_gain)
    if pilot_rx is not None:
        for frame, (left, right) in enumerate(pilot_rx):
            block, within = divmod(frame, FRAMES_PER_BLOCK)
            start = block*BLOCK_BYTES + BANK_BYTES + within*16
            pack_into("<i", wire, start, left)
            pack_into("<i", wire, start+8, right)
    cached = None
    stop, restore = blocks, blocks
    if rollback is not None:
        stop, restore = rollback
    for block in range(blocks):
        if block in stimulus:
            value, marker = stimulus[block]
            samples = (value,) * 8 if isinstance(value, int) else value
            if isinstance(value, int) and -32768 <= value <= 32767:
                samples = transmit(value, marker, block, dry_collision=(reconstruct_at is None or block < reconstruct_at))
            write_return(wire, block, samples)
            write_return(stock, block, samples)
        if block == reconstruct_at and not reconstruct_on_accept:
            cached = INITIAL_GAIN
        if block in accepted:
            cached = accepted[block]
        if block == stop:
            cached = STOP_GAIN
        if block == restore:
            cached = None
        if reopen is not None and block == reopen[0] and not reconstruct_on_accept:
            cached = INITIAL_GAIN
        if cached is not None:
            write_return(stock, block, reconstruction(stock, block, delay, cached))

    if marker_shift:
        assert 0<marker_shift<4 and stimulus and rollback is None and reopen is None
        # The TX bank boundary lands mid-bank at the DSP. Preserve the
        # contiguous sequence, including the partially dry first bank.
        def lane(frame):
            block,within=divmod(frame,4)
            return block*BLOCK_BYTES+BANK_BYTES+within*16
        for frame in range(blocks*4-1,min(stimulus)*4-1,-1):
            want=lane(frame)
            prev=lane(frame-marker_shift)
            wire[want:want+4]=wire[prev:prev+4]
            wire[want+8:want+12]=wire[prev+8:prev+12]
    if cross_return:
        from check_r5_wiring import route_returns
        route_returns(stock)
        route_returns(wire)
    native = fixture(*stock_regions, None, asm, stock, delay, blocks, 3, tremolo,
                     configured=False, blocks=blocks, master=master)
    candidate = fixture(*guarded_regions, None, asm, wire, delay, blocks, 3, tremolo,
                        configured=True, gate_commands=commands, installed=True, blocks=blocks, master=master)
    result_size = blocks * RESULT_BYTES
    native = run_elf(sim, OPTIONS, native, result_size)
    candidate = run_elf(sim, OPTIONS, candidate, result_size + 16 + UART_REPLY_BYTES)
    first = min(accepted, default=blocks) + bool(marker_shift)
    assert first == blocks or native != candidate[:result_size]
    usb_source = []
    for block in range(blocks):
        before, after = (unpack_from("<48i", audio, block*RESULT_BYTES) for audio in (native, candidate))
        assert before[:32] == after[:32], (block, "native mix, Master and SPORT0")
        assert before[33::2] == after[33::2], (block, "secondary SPORT1 output")
        copying = first <= block < stop
        if reopen is not None and block >= reopen[1]:
            copying = True
        mix = before[:8] if pre_master else before[8:16]
        expected = tuple(x & ~255 for x in mix) if copying else before[32::2]
        actual = after[32::2]
        if pilot_rx is not None and not copying:
            # Only the three least significant PCM bits of the A forward
            # slots can differ. The separate local/speaker checks above
            # continue to demand exact equality even during calibration.
            actual = tuple(x & ~0x700 for x in actual)
            expected = tuple(x & ~0x700 for x in expected)
        assert actual == expected, (block, "USB Master routing")
        if copying:
            usb_source.append(tuple(x >> 8 for x in after[32::2]))
    _, _, written, _ = unpack_from("<4I", candidate, result_size)
    pending = memoryview(candidate)[result_size+16:result_size+16+written]
    packets = []
    while pending:
        size = unpack_from(">H", pending)[0]
        assert size == 24 and len(pending) >= size+2
        packets.append(bytes(pending[2:2+size]))
        pending = pending[size+2:]
    return usb_source, packets


def test(sim, asm, *, rearm=False):
    raw = DUMP.read_bytes()
    regions = source(raw)
    resident, sizes = resident_image(raw, asm, rearm=rearm)
    image, extension = source(resident)
    extension.update({address: extract_region(resident, 2, address, size) for address, size in sizes.items()})
    guarded_regions = image, extension
    firmware = STOCK.read_bytes()
    assert sha256(firmware).hexdigest() == VSB_SHA
    stock = firmware[256:]
    transmit = native_transport(stock)
    initial = 0x3D1784B2
    collision = {0: (0x1234, initial), 1: (0x1234, initial+1)}
    assert transmit(0x1234, initial, 0, dry_collision=True) == transmit(0x1234, initial, 1)
    stand = (0xb6, 0x70, 0x7f)
    valid = native_session_frame(stock, initial, INITIAL_GAIN, 17)
    bad_checksum = (*valid[-1][:2], valid[-1][2]^1)
    wrong_channel = [(0xb5, control, value) for _, control, value in valid]
    invalid_frames = (valid[:4] + [valid[-1]] + valid[:-1] + [bad_checksum] + wrong_channel
                      + session_frame(initial, INITIAL_GAIN, 65)
                      + session_frame(0, INITIAL_GAIN, 17))
    incomplete = [(0, *stand), *((1, *msg) for msg in invalid_frames)]
    poll = (0xb6, SESSION_POLL, SESSION_VERSION)
    incomplete.append((2, *poll))
    _, responses = check(sim, asm, regions, guarded_regions, 17, incomplete, None, collision, {}, transmit)
    assert responses == []
    print("Unarmed: partial, invalid, wrong-channel and out-of-range sessions leave stock PCM unchanged.")
    wide_gain = tuple(sample for byte in initial.to_bytes(4, "big")
                      for sample in (0x20000, signed_pcm(byte << 16)))
    mismatch = [sample for byte in (initial+8).to_bytes(4, "big") for sample in tagged_pair(4444, byte)]
    mismatch[-1] = signed_pcm((mismatch[-1] & 0xffffff) ^ 0x10000)
    samples = {
        **collision,
        6: (wide_gain, initial),                   # Not a signed 16-bit gain.
        7: (2222, initial ^ 1),                    # One token byte damaged before admission.
        8: (-32768, initial),
        9: (1111, initial),                        # Previous block repeated while waiting for acknowledgement.
        10: (1111, initial),
        11: (4000, initial+65),                    # Too far ahead, even when encoded correctly.
        12: (32767, initial+3),                    # First two successor blocks were lost.
        13: (0, initial+4),
        14: (3333, 0),                             # Untagged return after rolling starts.
        15: (mismatch, initial+8),                 # Future token corrupted without updating its check bits.
        16: (-8193, initial+7),                    # Continue after missing several blocks.
    }
    poll_blocks = (7, 9, 13) if rearm else (1, 5, 6, 7, 9, 13)
    commands = [(0, *stand), *((1, *message) for message in valid),
                *((block, *poll) for block in poll_blocks)]
    usb, responses = check(sim, asm, regions, guarded_regions, 17, commands, 6, samples,
                           {8: -32768, 12: 32767, 13: 0, 16: -8193}, transmit,
                           reconstruct_on_accept=rearm)
    check_acknowledgements(stock, initial, responses)
    native_dry, _ = banks(17, BLOCKS)
    dry = {block: (reconstruction(native_dry, block, 17, STOP_GAIN), 0) for block in range(22, BLOCKS)}
    dry[23][0][-1] += 1
    dry[28] = (reconstruction(native_dry, 28, 17, 7191), 0)
    stop = session_frame(initial, STOP_GAIN, 126)
    confirm = session_frame(initial, STOP_GAIN, 127)
    wrong = session_frame(initial+1, STOP_GAIN, 126)
    rollback_commands = (commands + [(17, *msg) for msg in wrong + confirm] +
                         [(18, *msg) for msg in stop] + [(19, *poll)] +
                         [(20, *msg) for msg in session_frame(initial, STOP_GAIN+1, 127)] +
                         [(20, *poll)] + [(21, *msg) for msg in confirm] +
                         [(24, *poll), (26, *poll), (27, *poll)])
    _, rollback_responses = check(sim, asm, regions, guarded_regions, 17, rollback_commands, 6,
                                  {**samples, **dry}, {8: -32768, 12: 32767, 13: 0, 16: -8193},
                                  transmit, rollback=(18, 26), reconstruct_on_accept=rearm)
    assert tuple(reply[-1] for reply in rollback_responses) == (2, 3, 7, 10, 10, 26, 26, 32)
    print("DSP stopped Master, rejected a mismatched dry block, and restored native A after eight matched frames.")
    if rearm:
        next_seed = initial+32
        second = session_frame(next_seed, INITIAL_GAIN, 17)
        wrong_delay = session_frame(next_seed, INITIAL_GAIN, 18)
        reopening = rollback_commands + [(26, *msg) for msg in valid + wrong_delay] + [
            (27, *poll), *((27, *msg) for msg in second),
            (28, *poll), (29, *poll), (30, *poll)]
        reopening.sort(key=lambda event: event[0])
        reopened, replies = check(sim, asm, regions, guarded_regions, 17, reopening, 6,
            {**samples, **dry, 28: (2600, next_seed), 29: (2800, next_seed+1)},
            {8: -32768, 12: 32767, 13: 0, 16: -8193, 28: 2600, 29: 2800},
            transmit, rollback=(18, 26), reopen=(27, 28), reconstruct_on_accept=True)
        assert len(reopened) == (18-8)+(BLOCKS-28)
        assert tuple(reply[-1] for reply in replies[-4:]) == (32, 2, 3, 7)
        assert replies[-1] != rollback_responses[-1]
        print("The same running DSP refused a changed delay, then recorded again using its warmed history.")
        waiting = [(0, *stand), *((1, *msg) for msg in valid), (7, *poll),
                   *((12, *msg) for msg in second), (13, *poll), (17, *poll)]
        abandoned, confirmations = check(sim, asm, regions, guarded_regions, 17, waiting, 16,
            {16: (2777, next_seed)}, {16: 2777}, transmit, reconstruct_on_accept=True)
        assert tuple(confirmations) == (responses[0], replies[-3], replies[-2])
        assert len(abandoned) == BLOCKS-16
        print("An unconfirmed DSP start kept factory dry A/B, then a fresh seed recovered recording.")
    stage = check_loader(stock, resident)
    verify(stock, initial, INITIAL_GAIN, 17, responses, usb,
           (rollback_responses[3], rollback_responses[5], rollback_responses[-1]), STOP_GAIN, stage)
    print("Authorized by the factory MIDI dispatcher: native warm-up, delayed first marker, retries and dropout passed.")
    wrap = {0: (8192, 0xfffffffe), 1: (-1234, 0xffffffff), 2: (2345, 1)}
    rollover = [(0, *stand), *((0, *msg) for msg in session_frame(0xfffffffe, INITIAL_GAIN, 0))]
    _, responses_on_wrap = check(sim, asm, regions, guarded_regions, 0, rollover, 0, wrap, {0: 8192},
                                 transmit, reconstruct_on_accept=rearm)
    assert responses_on_wrap == []
    print("Token wrap cannot reactivate admission without a session. Local mix and secondary outputs matched.")
    validate(stock, usb[:24], count=24)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sim", required=True)
    parser.add_argument("--assembler", required=True)
    parser.add_argument("--objcopy", required=True)
    parser.add_argument("--rearm", action="store_true", help="also exercise the second native recording session")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="kdj-master-block-") as tmp:
        test(args.sim, lambda code: assemble(code, args.assembler, args.objcopy, Path(tmp)), rearm=args.rearm)
