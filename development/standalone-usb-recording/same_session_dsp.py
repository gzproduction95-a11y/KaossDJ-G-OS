"""Run caller-supplied simultaneous ADC/return rows through the complete DSP callback and trace sender."""

import argparse
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from struct import iter_unpack, pack, unpack_from
from tempfile import TemporaryDirectory

from check_dsp_mix import DUMP, DUMP_SHA
from check_dsp_trace_observer import HERE, assemble, run_callbacks
from check_dsp_trace_tx import OPTIONS, PROTOTYPE, SECTIONS, stock_queue_fixture
from dsp_trace_seal_fixture import native_seal, simulated_drain
from extract_dsp_region import extract_region


@dataclass(frozen=True)
class Capture:
    allocation: bytes
    sealed: bytes
    wire: bytes
    sport0_output: bytes = b""
    combined_nor: bytes = b""


def capture_rows(rows, session, *, sim, assembler, objcopy, resident_trigger=None,
                 master_trace=False, master=127, knob_change=None, mcu_stage=None):
    """Rows contain raw SPORT 32-bit words, ADC0 L/R, ADC1 L/R, return0 L/R, return1 L/R.

    Signed int32 and unsigned uint32 values are accepted, including the low byte.
    Every four consecutive rows form one callback. The fixture feeds two complete
    renderings through real factory code (without/with the passive observer),
    collects the observer's own heap allocation and only then starts its background
    seal and UART sender. Without a resident trigger the sender runs in a
    second DSP ELF. The resident path runs all three tasks in one instance,
    with their order and DMA completion provided by the fixture.
    When supplied, resident_trigger is the frame index and native three-byte
    control message at which the DSP receives the request. Rows before this
    index are played normally and are outside the returned 576-frame window.
    The optional offline Master profile retains the four ADC words, stereo
    post-Master and stereo pre-Master in place of the four return words.
    """
    if not isinstance(session, int) or not 0 <= session < 1 << 14:
        raise ValueError("session must be a 14-bit integer")
    frames = []
    for row in rows:
        values = tuple(row)
        if len(values) != 8 or any(not isinstance(v, int) or not -(1 << 31) <= v < 1 << 32 for v in values):
            raise ValueError("each row requires eight signed/unsigned 32-bit integers")
        frames.append(tuple(v & 0xffffffff for v in values))
    if not frames or len(frames) % 4:
        raise ValueError("a complete nonempty set of four-frame callbacks is required")
    if not 0 <= master <= 127 or resident_trigger is None and (master_trace or master != 127 or knob_change):
        raise ValueError("Master tracing or gain selection requires a resident capture")
    if mcu_stage is not None and not master_trace:
        raise ValueError("the shared NOR image requires the DSP Master capture profile")
    stock = DUMP.read_bytes()
    if sha256(stock).hexdigest() != DUMP_SHA:
        raise ValueError("unexpected DSP SPI source")
    sport0_output = b""
    combined_nor = b""
    with TemporaryDirectory(prefix="kdj-same-session-") as tmp:
        directory = Path(tmp)

        def asm(source):
            return assemble(source, assembler, objcopy, directory)

        if resident_trigger is not None:
            from check_dsp_background_layout import INTERLEAVED_CONTEXT_SIZE, build_resident_layout, interleaved_fixture
            from check_dsp_trace_resident import FRAMES, STREAM, master_rows, sessions, trial_image
            from dsp_trace_transfer import recover
            start, message = resident_trigger
            if start < 0 or start % 4 or len(frames) < start+FRAMES or bytes(message) != bytes.fromhex("b6707e"):
                raise ValueError("invalid resident trigger or audio window")
            trigger = (message[0],message[2])
            observer = trial_image(stock,asm,master_trace=master_trace)
            image,_,transport_size = build_resident_layout(observer,asm,master_trace=master_trace)
            if mcu_stage is not None:
                from check_master_stage_loader import add_stage
                image = combined_nor = add_stage(image,mcu_stage)
            lengths = [min(14,STREAM-offset) for offset in range(0,STREAM,14)]
            wire_size = sum(23+n+(n+6)//7 for n in lengths)
            background = interleaved_fixture(image,asm,transport_size,wire_size,session=session)
            # Keep the stock workload running after the 12-ms retained window.
            target = max(len(frames),start+4*1700)
            rendered = frames+frames[-4:]*((target-len(frames))//4)
            original = sessions(stock,asm,sim,"original",patched=False,tremolo=True,rows=rendered,
                                trigger_at=start//4,trigger=trigger,master=master,knob_change=knob_change)
            patched, sealed, report = sessions(image,asm,sim,"resident",patched=True,
                                               tremolo=True,rows=rendered,report=True,
                                               trigger_at=start//4,trigger=trigger,background=background,
                                               master_trace=master_trace,master=master,knob_change=knob_change)
            assert original == patched
            if master_trace:
                frames = list(master_rows(rendered, original, start//4))
                # Retain the factory's outgoing SPORT DMA blocks separately
                # so a receiver model can take samples from the original wire.
                sport0_output = b"".join(original[i*192:i*192+64]
                                        for i in range(start//4,(start+FRAMES)//4))
            else:
                frames = frames[start:start+FRAMES]
            wire = report[INTERLEAVED_CONTEXT_SIZE:]
            allocation = sealed
            _, digest = recover(wire,session,master_trace=master_trace)
            assert digest == sha256(sealed[12:-4]).hexdigest()
        else:
            observer = asm((HERE / "dsp_trace_observer.S").read_text())
            allocation = run_callbacks(stock, observer, asm, sim, rows=frames)
            sender = asm((HERE / "dsp_trace_tx.S").read_text())
            finalizer = asm((HERE / "dsp_trace_seal.S").read_text())
            drain = simulated_drain(assembler, objcopy, directory)
            sections = [(f".factory{a:x}", a, extract_region(stock, 2, a, n)) for a,n in SECTIONS]
            sections.append((".sender", PROTOTYPE, sender))
            sealed, wire = native_seal(sim, OPTIONS, sections, finalizer, PROTOTYPE,
                                       stock_queue_fixture(), drain, session, allocation)
    expected = b"".join(pack("<8I", *frame) for frame in frames)
    assert unpack_from("<3I", sealed)[1:] == (len(frames), len(frames))
    assert allocation[12:-4] == sealed[12:-4] == expected
    return Capture(allocation, sealed, wire, sport0_output, combined_nor)


def read_usb(wire):
    """Return (12-byte descriptor, raw eight-column payload) read through simulated MCU EP0.

    Supplies only actual UART-stream bytes to the MCU. Reassembly checks transport
    session, generation and end-to-end CRC. It does not seed any host or MCU
    buffer with the DSP's expected object.
    """
    from check_recording import VSB_SHA
    from check_trace_mailbox_ep0 import check

    rom = (HERE.parent / "official/KaossDJ_v0106.vsb").read_bytes()
    if sha256(rom).hexdigest() != VSB_SHA:
        raise ValueError("unexpected original MCU VSB")
    return check(rom[256:], wire)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rows", type=Path, help="little-endian eight-u32 raw frames")
    parser.add_argument("--session", required=True, type=int)
    parser.add_argument("--sim", required=True)
    parser.add_argument("--assembler", required=True)
    parser.add_argument("--objcopy", required=True)
    parser.add_argument("--usb", action="store_true", help="also run the simulated MCU IRQ/USB readback")
    args = parser.parse_args()
    data = args.rows.read_bytes()
    result = capture_rows(iter_unpack("<8I", data), args.session, sim=args.sim,
                          assembler=args.assembler, objcopy=args.objcopy)
    print(f"session {args.session}, {len(data)//32} frames, {len(result.wire)} native FIFO bytes")
    if args.usb:
        descriptor, pcm = read_usb(result.wire)
        assert descriptor == result.sealed[:12] and pcm == data
        print(f"USB readback matches supplied rows including all low bits. PCM SHA-256 {sha256(pcm).hexdigest()}.")
