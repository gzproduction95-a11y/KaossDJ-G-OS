"""Check Master recording with KDP7's captured audio, entirely offline."""
from argparse import ArgumentParser
from base64 import b64decode
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from json import loads
from pathlib import Path
from struct import iter_unpack, pack
from tempfile import TemporaryDirectory

from check_dsp_gain_reconstruction import reference
from check_dsp_mix import ENTRY, HALT, SIM_OPTIONS, call, constant, halfwords, make_elf, readout, run_elf
from check_dsp_trace_observer import HERE, assemble
from dsp_trace_capture import decode_capture


STOCK = HERE.parent / "official/KaossDJ_v0106.vsb"
CODE, SAMPLER, INPUT, OUTPUT, STACK = 0x700000, 0x710000, 0x400000, 0x600000, 0x1e000
OBJECT, DESCRIPTOR, SCRATCH = 0x600400, 0x600408, 0x600410
WINDOW, MAX_DELAY, FRAMES = 96, 64, 576


def read_record(path):
    record = loads(path.read_text())
    pcm = b64decode(record["dsp_pcm_b64"], validate=True)
    descriptor = b64decode(record["descriptor_b64"], validate=True)
    if (record["profile"], record["sample_rate"]) != ("KDL1", 48000):
        raise ValueError(f"{path.name} is not a 48 kHz KDP7 live capture")
    if sha256(pcm).hexdigest() != record["dsp_pcm_sha256"] or len(pcm) != FRAMES * 32:
        raise ValueError(f"{path.name} has an incomplete or damaged PCM window")
    decode_capture(descriptor, pcm, master_trace=True)
    return tuple(iter_unpack("<8i", pcm)), record["mcu_receive"]


def calibration_window(adc, delay, gain, *, right_delay=None, missing=False):
    """Supply modeled dry returns. The KDP7 recordings have no DSP RX return tap."""
    right_delay = delay if right_delay is None else right_delay
    result = bytearray()
    for frame, (left, right) in enumerate(adc[:WINDOW]):
        returned = tuple(
            0 if missing or frame < lag else reference(adc[frame - lag][side] >> 8, gain) << 8
            for side, lag in enumerate((delay, right_delay))
        )
        result += pack("<4i", left, right, *returned)
    return bytes(result)


def check_captured_wiring(captures):
    (audio, blocks), (quiet, quiet_blocks) = captures
    # The first diagnostic window contains the ADCs and the actual MCU RX.
    # All four lanes must match at one offset, with no gain or polarity fit.
    assert tuple(block["frame"] for block in blocks) == (60, 124, 188)
    offset_range = range(-blocks[0]["frame"], FRAMES - blocks[-1]["frame"] - 3)
    offsets = [
        offset for offset in offset_range
        if all(tuple(row[adc] >> 8 for row in audio[b["frame"]+offset:b["frame"]+offset+4])
               == tuple(b["lanes"][lane])
               for b in blocks for lane, adc in enumerate((2, 3, 0, 1)))
    ]
    assert len(offsets) == 1 and any(any(row[4:6]) for row in audio)
    # This capture after re-entry must remain quiet in the actual Master rows.
    assert any(any(row[2:4]) for row in quiet) and not any(any(row[4:8]) for row in quiet)
    assert max(abs(sample) for b in quiet_blocks for lane in b["lanes"] for sample in lane) <= 1
    print("Actual KDP7 data: both stereo ADC pairs matched MCU RX exactly; second Master window was silent.")


def check_calibrator(args, captures):
    cases = []
    for frames, _ in captures:
        raw = tuple(row[2:4] for row in frames)
        cases.extend((calibration_window(raw, delay, 6001), 6001, delay)
                     for delay in range(MAX_DELAY + 1))
        cases.extend([
            (calibration_window(raw, 28, -8193), -8193, 28),
            (calibration_window(raw, 28, 6001), 6002, -1),
            (calibration_window(raw, 28, 6001), 0x10000 + 6001, -1),
            (calibration_window(raw, 28, 6001, right_delay=29), 6001, -1),
            (calibration_window(raw, 28, 6001, missing=True), 6001, -1),
            (calibration_window(raw, 28, 0), 0, -1),
        ])
        periodic = raw[:8] * (WINDOW // 8)
        cases.append((calibration_window(periodic, 28, 6001), 6001, -1))
        quiet_adc = tuple(row[:2] for row in frames)
        cases.append((calibration_window(quiet_adc, 28, 257), 257, 28))
        cases.append((calibration_window(quiet_adc, 28, 47), 47, -1))

    with TemporaryDirectory(prefix="kdj-master-calibration-") as tmp:
        source = (HERE / "dsp_master_calibrate.S").read_text()
        kernel = assemble(source, args.assembler, args.objcopy, Path(tmp))
        source = (HERE / "dsp_master_calibration_rx.S").read_text()
        collector = assemble(source, args.assembler, args.objcopy, Path(tmp))

    inputs = bytearray()
    program = bytearray(constant(14, STACK))
    for idx, (window, gain, _) in enumerate(cases):
        program += constant(9, DESCRIPTOR+4) + constant(0, 0) + halfwords(0x9308)
        for start in range(0, len(window), 64):
            bank = INPUT + len(inputs)
            for adc_l, adc_r, return_l, return_r in iter_unpack("<4i", window[start:start+64]):
                inputs += pack("<4i", return_l, adc_l, return_r, adc_r)
            program += constant(9, OBJECT+4) + constant(0, bank) + halfwords(0x9308)
            program += constant(1, DESCRIPTOR) + call(SAMPLER, OBJECT)
        # A full collector must return before touching these null arguments.
        program += constant(1, DESCRIPTOR) + call(SAMPLER, 0)
        program += constant(1, gain) + call(CODE, SCRATCH)
        program += constant(9, OUTPUT + idx * 4) + halfwords(0x9308)
    program += readout(((OUTPUT, len(cases) * 4), (DESCRIPTOR, 8), (SCRATCH+WINDOW*16, 4)))
    program += halfwords(0x6000, HALT)
    elf = make_elf([(".fixture", ENTRY, program), (".kernel", CODE, kernel),
                    (".sampler", SAMPLER, collector), (".witnesses", INPUT, inputs),
                    (".answers", OUTPUT, bytes(len(cases)*4)),
                    (".object", OBJECT, pack("<4I", 0, 0, SCRATCH, 0)),
                    (".scratch", SCRATCH, bytes(WINDOW*16) + b"SAFE")])
    options = (*SIM_OPTIONS[:-1], "--watch-cycles-break=5000000")
    result = run_elf(args.sim, options, elf, len(cases)*4 + 12)
    assert result[-12:] == pack("<2I", SCRATCH, WINDOW) + b"SAFE"
    for idx, ((_, _, expected), (observed,)) in enumerate(zip(cases, iter_unpack("<i", result[:-12]))):
        assert observed == expected, (idx, observed, expected)
    print(f"DSP delay check: {len(cases)} native cases including both captured ADC inputs and all 65 delays.")


def check_usb(args, captures):
    from check_automatic_master import tagged_pair
    from check_dsp_master_block_gate import SESSION_POLL, SESSION_VERSION, check, resident_image, session_frame
    from check_dsp_master_runtime import DUMP, source
    from extract_dsp_region import extract_region
    from check_master_gain_bridge import validate
    from check_master_resident_startup import AUTO_DELAY
    from check_master_combined import validate_build, wire_test

    stock = STOCK.read_bytes()[256:]
    for frames, _ in captures:
        blocks = [tuple(sample >> 8 for row in frames[start:start+4] for sample in row[4:6])
                  for start in range(0, len(frames), 4)]
        validate(stock, blocks, count=len(blocks))

    # Put independent measured waveforms on both simulated Decks. The second
    # capture contributes its audible ADC, assigned to B for this benchmark.
    block_count = 56
    channels = [tuple(tuple(s >> 8 for s in row[2:4]) for row in frames[:4*block_count])
                for frames, _ in captures]
    quiet_adc = [tuple(s >> 8 for s in row[:2]) for row in captures[0][0][:4*block_count]]
    for track in channels:
        assert any(left and right and left != right for left, right in track)
    with TemporaryDirectory(prefix="kdj-master-replay-") as tmp:
        def asm(text):
            return assemble(text, args.assembler, args.objcopy, Path(tmp))

        factory = DUMP.read_bytes()
        native = source(factory)
        candidate, extra_sizes = resident_image(factory, asm, rearm=True, autocal=True)
        code, extra = source(candidate)
        extra.update({address: extract_region(candidate, 2, address, size)
                      for address, size in extra_sizes.items()})
        gain, seed, quiet = 6001, 0x41d1234, (0, 0)
        for delay in (0, 28, 64):
            armed_at = 28 + (delay+3)//4
            commands = [(0, 0xb6, 0x70, 0x7f)] + [(1, *msg) for msg in session_frame(seed, gain, AUTO_DELAY)]
            commands += [(at, 0xb6, SESSION_POLL, SESSION_VERSION) for at in (10, 25, armed_at-1, armed_at+2)]
            accepted = {block: (gain if block % 2 else 8192) for block in range(armed_at, block_count)}
            markers = {
                block: (tuple(sample for digit in (seed+block-armed_at).to_bytes(4, "big")
                              for sample in tagged_pair(a_gain, digit)), 0)
                for block, a_gain in accepted.items()
            }
            for active_a, active_b in ((True, False), (False, True), (True, True)):
                # The B-only run uses measured low-level ADC noise as A's
                # calibration witness, without feeding a second music track.
                adc = [(a if active_a else noise, b if active_b else quiet)
                       for a, b, noise in zip(*channels, quiet_adc)]
                routed, replies = check(args.sim, asm, native, (code, extra), delay, commands, armed_at,
                                        markers, accepted, None, reconstruct_on_accept=True, adc_frames=adc,
                                        blocks=block_count, constant_gain=gain)
                assert len(routed) == block_count-armed_at and any(any(block) for block in routed)
                assert replies[0][-1] == 2 and replies[-1][-1] in (3, 7)
                assert len(replies) == (3 if delay == 0 else 2), (delay, replies)
                # Play the exact output of the candidate Blackfin routine into
                # the simulated SSI2 and verify USB's PCM against that stream.
                with redirect_stdout(StringIO()):
                    validate(stock, routed, count=len(routed)//12*12)
        check_silent_a(args, asm, native, (code, extra), stock, captures)
        print("Resident calibration followed by A, B and A+B Master USB replay passed at three modeled delays.")
        built = validate_build(factory,candidate)
        def capture(**options):
            return wire_test(args,asm,native,(code,extra),captures,built,**options)
        b = capture()
        assert b == capture(gain=0)
        joined = capture(late_a=True)
        assert joined[:76*24] == b[:76*24] and joined[76*24:] != b[76*24:]
        both = capture(active=True)
        assert b != both and both != capture(active=True,tremolo=False)
        half = capture(active=True,master=64)
        assert not any(capture(active=True,master=0))
        def peak(blob):
            return max(abs(int.from_bytes(blob[i:i+3],"little",signed=True)) for i in range(0,len(blob),3))
        assert 0 < peak(half) < peak(both)
        print("USB peak at Master 0, 64, 127:",0,peak(half),peak(both))
    check_candidate_boot(built[0][256:],built[1],factory)
    if args.storage:
        from check_master_combined import host_test
        host_test(factory,candidate,full=True)


def check_silent_a(args, asm, native, candidate, stock, captures):
    from check_automatic_master import tagged_pair
    from check_dsp_master_block_gate import RESULT_BYTES, SESSION_POLL, SESSION_VERSION, check, session_frame
    from check_dsp_master_runtime import OPTIONS, banks, fixture
    from check_master_gain_bridge import validate
    from check_master_resident_startup import AUTO_DELAY, CONTEXT, SUPERVISED_BASE, linked_resident_stage
    from check_recording import GAIN, INPUT as PCM_INPUT, OUTPUT as PCM_OUTPUT, STATE, call as arm_call, machine, read
    from struct import unpack_from
    from unicorn.arm_const import UC_ARM_REG_R4

    count, gain, seed = 76, 6001, 0x41d1234
    input_frames = [((0, 0), tuple(s >> 8 for s in row[2:4]))
                    for row in captures[1][0][:4*count]]
    commands = [(0, 0xb6, 0x70, 0x7f)] + [(1, *msg) for msg in session_frame(seed, gain, AUTO_DELAY)]
    dry, _ = banks(0, count, adc_frames=input_frames, count=count, constant_gain=gain)
    program = fixture(*candidate, None, asm, dry, 0, count, 3, True, configured=True,
                      gate_commands=commands, installed=True, blocks=count)
    wire = run_elf(args.sim, OPTIONS, program, count*RESULT_BYTES+16+384)
    stage, locations = linked_resident_stage(AUTO_DELAY)
    original, recorder = machine(stock), machine(stock)
    recorder.mem_write(SUPERVISED_BASE, stage)
    recorder.mem_write(CONTEXT, pack("<I", seed) + bytes(56))
    returned = []
    for block, frame in enumerate(range(0, 4*count, 4)):
        tx = tuple(x & ~255 for x in unpack_from("<16i", wire, block*RESULT_BYTES+128)[::2])
        pcm = tuple(sample for pair, (_, b) in zip(zip(tx[::2],tx[1::2]), input_frames[frame:frame+4])
                    for sample in (*pair, *(s<<8 for s in b)))
        for cpu in (original, recorder):
            cpu.mem_write(GAIN+2, pack("<hh", gain, 8192))
            cpu.mem_write(PCM_INPUT, pack("<16i", *pcm))
        arm_call(original, 0x8100)
        recorder.reg_write(UC_ARM_REG_R4, STATE)
        arm_call(recorder, locations["master_session_audio.S"])
        wanted = unpack_from("<16i", read(original, PCM_OUTPUT, 64))
        actual = unpack_from("<16i", read(recorder, PCM_OUTPUT, 64))
        assert actual[2::4] == wanted[2::4] and actual[3::4] == wanted[3::4]
        expected = tx if 1 <= block < 25 else (0,)*8
        assert tuple(sample for i, sample in enumerate(actual) if i % 4 in (0,1)) == expected, (block, tx, actual, expected)
        returned.extend(zip(actual[0::4], actual[1::4]))

    for delay in (0, 7, 28, 64):
        armed_at = 44 + (delay+3)//4
        accepted = {block: gain for block in range(armed_at, count)}
        markers = {
            block: (tuple(sample for digit in (seed+block-armed_at).to_bytes(4,"big")
                          for sample in tagged_pair(gain,digit)), 0)
            for block in accepted
        }
        polls = [(at, 0xb6, SESSION_POLL, SESSION_VERSION) for at in (25, 41, armed_at-1, armed_at+2)]
        incoming = ([(0,0)]*delay + returned)[:4*count]
        routed, replies = check(args.sim, asm, native, candidate, delay, commands+polls, armed_at,
                                markers, accepted, None, reconstruct_on_accept=True, adc_frames=input_frames,
                                blocks=count, constant_gain=gain, pilot_rx=incoming)
        assert len(routed) == count-armed_at and any(any(block) for block in routed)
        assert replies[0][-1] == 2 and replies[-1][-1] in (3,7)
        assert len(replies) == (3 if delay == 0 else 2)
        with redirect_stdout(StringIO()):
            validate(stock, routed, count=len(routed)//12*12)
    no_echo = [(0,0)] * (4*count)
    routed, replies = check(args.sim, asm, native, candidate, 28, commands+polls, None, {}, {}, None,
                            reconstruct_on_accept=True, adc_frames=input_frames,
                            blocks=count, constant_gain=gain, pilot_rx=no_echo)
    assert not routed and not replies
    print("Cold B-only: native DSP probe and native MCU echo restored local B bit for bit at four modeled delays.")
    print("When the probe is lost, local audio stays unchanged and the DSP refuses to switch to Master.")


def check_candidate_boot(candidate, target, factory):
    from check_master_resident_startup import ROOT, read_boot
    from check_readback_ipl_receiver import END, IPL_PAGE, PACKET, PAGE, START, boot_choice, replay
    archive = ROOT / "incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip"
    directory = ROOT / "固件交付/通用诊断-一次安装测试"
    current = (directory / "KaossDJ_1.06_KDP7_组合诊断_TEST.vsb").read_bytes()[256:]
    boot = read_boot(archive)
    entry_page = slice(IPL_PAGE-START, IPL_PAGE-START+PAGE)
    assert current[entry_page] == candidate[entry_page]
    from check_master_combined import first_app
    for before, after in ((first_app(),candidate),(current, candidate), (candidate, current), (candidate, STOCK.read_bytes()[256:])):
        packets = [(address, after[address-START:address-START+PACKET])
                   for address in range(START, END, PACKET)]
        state, written, operations = replay(boot, before, packets)
        assert state == "complete" and written == after
        if before==first_app():
            assert {a for _,a,_ in operations}=={0x5000,0xfc00}
        assert boot_choice(boot, written, force_ipl=True) == "IPL"
        assert boot_choice(boot, written) == "application"
        assert all(address != IPL_PAGE for _, address, _ in operations)
        for kind, address, _ in (operations[0], operations[len(operations)//2-1], operations[-2]):
            state, partial, _ = replay(boot, before, packets, cut=(kind, address))
            assert state == "cut" and boot_choice(boot, partial) == "IPL"
            state, written, operations = replay(boot, partial, packets)
            assert state == "complete" and written == after
            assert all(address != IPL_PAGE for _, address, _ in operations)
    changed = [at for at in range(0, len(factory), 4096)
               if target[at:at+4096] != factory[at:at+4096]]
    print("Physical IPL image in simulation: KDP8/KDP7 → R2 → KDP7 or stock; 12 interrupted retries, entry page untouched.")
    print(f"Candidate changes {len(changed)} external sectors: " + ", ".join(f"0x{at:05x}" for at in changed))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("capture", nargs=2, type=Path)
    for name in ("sim", "assembler", "objcopy"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--usb", action="store_true")
    parser.add_argument("--storage", action="store_true", help="also test full USB installation and recovery")
    args = parser.parse_args()
    if args.storage and not args.usb:
        parser.error("--storage requires --usb")
    captures = tuple(read_record(path) for path in args.capture)
    check_captured_wiring(captures)
    check_calibrator(args, captures)
    if args.usb:
        check_usb(args, captures)


if __name__ == "__main__":
    main()
