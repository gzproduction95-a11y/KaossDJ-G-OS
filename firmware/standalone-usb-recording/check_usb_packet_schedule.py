"""Compare USB IN ring ownership through native SOF and uDMA interrupts."""

import argparse
from collections import Counter
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0

from analyze_capture import periodic_timing, probe_samples
from capture_profile import APP_ADDRESS
from check_dma_capture import DMA_BANKS, ISR, ssi_words
from check_integrated import DMA_CHANNEL_ENABLE, EP3_CSR, USB_SOF, USB_TX_DMA, USB_TX_FIFO
from check_recording import PACKET_READ_INDEX, PACKET_WRITE_INDEX, STATE, VSB_SHA, packet_index, read
from check_usb_timing import prepare_capture
from firmware_layout import build_application

DMA_STATUS = 0x400ff504
STOCK_READY = 0x20002ad3
CAPTURE_READY = 0x20000404
TX_DMA_CHANNEL = 1 << 28
USB_DMA_ISR = 0xdd58
READ_DMA_MODE = 0x01000700
COMPLETION_GATE = 0x8ae0 - APP_ADDRESS
RIGHT_CHANNEL_OFFSET = 200000


def replay(stock, candidate, *, controller, original_gate, completion_us, token_us, frames,
           ready_before_queue=False, ssi_phase_us=0, snapshot_at_launch=False, latch_completion=False):
    if original_gate:
        candidate = (candidate[:COMPLETION_GATE] + stock[COMPLETION_GATE:COMPLETION_GATE + 4]
                     + candidate[COMPLETION_GATE + 4:])
    pipe = prepare_capture(stock, candidate, controller=controller)
    cpu = pipe.cpu
    # Separately test readiness before the queue is primed. For the normal timing
    # comparison align the start state so this one-off difference cannot persist.
    cpu.mem_write(STOCK_READY, bytes([ready_before_queue]))
    rom_dma_table = 0x01000600
    cpu.mem_write(0x01000054, pack("<I", rom_dma_table))
    cpu.mem_write(rom_dma_table + 0x40, pack("<I", READ_DMA_MODE | 1))
    cpu.mem_write(READ_DMA_MODE, b"\x70\x47")
    completed = 0
    block = 0
    launch_ready = False

    def dma_mode(machine, _address, _size, _data):
        machine.reg_write(UC_ARM_REG_R0, 0 if machine.reg_read(UC_ARM_REG_R0) == completed else 3)

    def advance_audio(time_us):
        nonlocal completed, block
        while (block + 1) * 4 * 1_000_000 <= (time_us - ssi_phase_us) * 44_100:
            completed, rx_a, rx_b, _, _ = DMA_BANKS[block % 2]
            first = block * 4 + 1
            pcm = ssi_words(value for n in range(first, first + 4) for value in (n, n + RIGHT_CHANNEL_OFFSET))
            # Feed the same reference into both stereo inputs to isolate USB behavior.
            for offset in (rx_a, rx_b):
                cpu.mem_write(STATE + offset, pcm)
            pipe.service(ISR)
            block += 1

    cpu.hook_add(UC_HOOK_CODE, dma_mode, begin=READ_DMA_MODE, end=READ_DMA_MODE)
    if latch_completion:
        def completion_gate(machine, _address, _size, _data):
            machine.reg_write(UC_ARM_REG_R0, int(launch_ready))
            machine.reg_write(UC_ARM_REG_PC, 0x8ae5)

        cpu.hook_add(UC_HOOK_CODE, completion_gate, begin=0x8ae0, end=0x8ae0)
    fifo = None
    packets = []
    trace = []
    metrics = Counter()
    for ms in range(1, frames + 1):
        sof = ms * 1000
        advance_audio(sof)
        if not ready_before_queue and int.from_bytes(read(cpu, CAPTURE_READY, 2), "little"):
            cpu.mem_write(STOCK_READY, b"\1")
        read_slot = packet_index(cpu, PACKET_READ_INDEX)
        write_slot = packet_index(cpu, PACKET_WRITE_INDEX)
        pipe.interrupt(bus_status=USB_SOF)
        dma = bool(int.from_bytes(read(cpu, DMA_CHANNEL_ENABLE, 4), "little") & TX_DMA_CHANNEL)
        if dma:
            assert fifo is None
            src_end, dst, control = unpack("<III", read(cpu, USB_TX_DMA, 12))
            length = ((control >> 4) & 0x3ff) + 1
            assert dst == USB_TX_FIFO and length % 6 == 0 and control >> 24 == 0xc0
            source = src_end + 1 - length
            at_launch = read(cpu, source, length)
            launch_ready = bool(int.from_bytes(read(cpu, CAPTURE_READY, 2), "little"))
        advanced = False
        packet = None
        for when, event in sorted(((completion_us, "dma"), (token_us, "in"))):
            advance_audio(sof + when)
            if event == "dma" and dma:
                at_completion = read(cpu, source, length)
                metrics["changed_while_dma_pending"] += at_completion != at_launch
                fifo = at_launch if snapshot_at_launch else at_completion
                complete_ready = bool(int.from_bytes(read(cpu, CAPTURE_READY, 2), "little"))
                cpu.mem_write(DMA_CHANNEL_ENABLE, bytes(4))  # Hardware clears a completed basic descriptor.
                cpu.mem_write(DMA_STATUS, pack("<I", TX_DMA_CHANNEL))
                pipe.service(USB_DMA_ISR)
                cpu.mem_write(DMA_STATUS, bytes(4))  # The real status register is write-one-to-clear.
                assert pipe.registers[EP3_CSR] & 1, "Original handler did not arm EP3"
                advanced = packet_index(cpu, PACKET_READ_INDEX) != read_slot
                if advanced:
                    assert packet_index(cpu, PACKET_READ_INDEX) == (read_slot + 1) % 3
                metrics["pointer_did_not_advance"] += not advanced
                metrics["advanced_on_empty"] += advanced and not launch_ready
                metrics["primed_between_submit_and_completion"] += complete_ready and not launch_ready
            elif event == "in" and fifo is not None:
                packet, fifo = fifo, None
                pipe.registers[EP3_CSR] &= ~1  # Successful host IN clears TXRDY.
        trace.append((read_slot, write_slot, advanced, None if packet is None else len(packet) // 6))
        packets.append(packet)
    return packets, trace, metrics


def summarize(packets, metrics):
    previous = None
    counts = Counter()
    first_gap = None
    for ms, packet in enumerate(packets, start=1):
        if packet is None:
            if ms > 20:
                counts["missing_USB_slots"] += 1
            continue
        if not any(packet):
            if ms > 20:
                counts["silent_packets"] += 1
            continue
        for offset in range(0, len(packet), 6):
            first = int.from_bytes(packet[offset:offset + 3], "little")
            second = int.from_bytes(packet[offset + 3:offset + 6], "little")
            if ms > 20 and second - first != RIGHT_CHANNEL_OFFSET:
                counts["invalid_frame_data"] += 1
            if ms > 20 and previous is not None and first != previous + 1:
                counts["sample_jumps"] += 1
                counts["sample_jumps_2_or_more"] += abs(first - previous - 1) >= 2
                if first_gap is None:
                    first_gap = (ms, previous, first)
            previous = first
    return dict(metrics + counts), first_gap


def probe_timing(packets):
    reference = probe_samples(44100, 1)
    values = []
    for packet in packets[20:]:
        if packet is None:
            continue  # Packet loss is reported separately. No host concealment is assumed.
        for offset in range(0, len(packet), 6):
            sample_id = int.from_bytes(packet[offset:offset + 3], "little")
            values.append(reference[(sample_id - 1) % len(reference)] if sample_id else 0)
    timing = periodic_timing(values, 44100)
    return None if timing is None else tuple(round(x, 4) for x in timing[:2])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock_vsb", type=Path)
    parser.add_argument("diagnostic_vsb", type=Path)
    parser.add_argument("--frames", type=int, default=1200, choices=range(21, 3501), metavar="21..3500")
    parser.add_argument("--ready-before-queue", action="store_true",
                        help="Assert the native ready flag before any PCM packets have been built")
    parser.add_argument("--ssi-phase-us", type=int, default=0,
                        help="Shift the modeled arrival clock relative to USB SOF")
    parser.add_argument("--snapshot-at-launch", action="store_true",
                        help="Read the entire DMA source at submit instead of at completion")
    parser.add_argument("--dma-us", type=int, help="Test just one DMA completion offset")
    parser.add_argument("--token-us", type=int, help="Test just one host IN token offset")
    args = parser.parse_args()
    schedules = ((8, 250), (40, 250), (100, 500), (250, 500), (750, 250))
    if args.dma_us is not None or args.token_us is not None:
        if any(value is None or not 0 <= value < 1000 for value in (args.dma_us, args.token_us)):
            parser.error("Provide both DMA and token offsets in the range 0–999 us")
        schedules = ((args.dma_us, args.token_us),)
    original = args.stock_vsb.read_bytes()
    assert sha256(original).hexdigest() == VSB_SHA
    stock = original[256:]
    diagnostic = args.diagnostic_vsb.read_bytes()
    assert diagnostic[:256] == original[:256]
    candidate = build_application(stock, master_return=True, capture_before_gain=True, capture_ssi0=True)
    assert diagnostic[256:] == candidate
    for dma, token in schedules:
        print(f"Modeled DMA completion +{dma} us, host IN +{token} us", flush=True)
        results = []
        for label, controller, original_gate, latch_completion in (
            ("Controller", True, False, False), ("Standalone", False, False, False),
            ("Standalone + original ready gate", False, True, False),
            ("Standalone + submit-time gate (model only)", False, False, True),
        ):
            packets, trace, counts = replay(stock, candidate, controller=controller,
                                           original_gate=original_gate, completion_us=dma,
                                           token_us=token, frames=args.frames,
                                           ready_before_queue=args.ready_before_queue,
                                           ssi_phase_us=args.ssi_phase_us, snapshot_at_launch=args.snapshot_at_launch,
                                           latch_completion=latch_completion)
            results.append((packets, trace))
            print(f"  {label}: {summarize(packets, counts)}, "
                  f"1 kHz phase component {probe_timing(packets)} samples equivalent", flush=True)
        reference = results[1]
        for label, (packets, traces) in zip(("Controller", "Standalone + original gate",
                                             "Standalone + submit-time gate"),
                                            (results[0], results[2], results[3])):
            print(f"  {label} vs Standalone: "
                  f"{sum(a != b for a, b in zip(packets[20:], reference[0][20:]))} packet differences, "
                  f"{sum(a != b for a, b in zip(traces[20:], reference[1][20:]))} ring trace differences",
                  flush=True)


if __name__ == "__main__":
    main()
