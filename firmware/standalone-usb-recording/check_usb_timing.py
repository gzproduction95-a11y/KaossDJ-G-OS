"""Replay continuous SSI arrivals and 1 ms USB frames through the integrated 1.06 app."""

import argparse
from collections import Counter
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0

from capture_profile import APP_ADDRESS, CONFIG_ADDRESS, capture_configuration
from check_dma_capture import DMA_BANKS, ISR, ssi_words
from check_ep0 import ControlPipe, enumerate_device, request
from check_integrated import (
    DMA_CHANNEL_ENABLE, EP3_CSR, USB_RESET, USB_SOF, USB_TX_DMA, USB_TX_FIFO,
    StartupPipe, board_ready, finish_usb_startup, start_usb,
)
from check_recording import GAIN, MODE, OUTPUT, STATE, VSB_SHA, read
from firmware_layout import build_application


def prepare_capture(stock, application, *, controller=False, capture_48khz=False, initialize=False, boot=None):
    pipe = StartupPipe(application, boot=boot)
    cpu = pipe.cpu
    if initialize:
        ControlPipe.service(pipe,0xd944,instruction_limit=500_000)  # Copy native SRAM defaults.
    start_usb(pipe, controller=controller, expected=True)
    pipe.interrupt(bus_status=USB_RESET)
    if controller:
        start = CONFIG_ADDRESS - APP_ADDRESS
        size = int.from_bytes(stock[start + 2:start + 4], "little")
        configuration = stock[start:start + size]
    else:
        configuration = capture_configuration(stock, stock_alternate=2 if capture_48khz else 1)
    enumerate_device(pipe, configuration)
    finish_usb_startup(pipe, host_configured=True)
    cpu.mem_write(MODE, bytes([controller]))
    board_ready(pipe, 0 if controller else 0x7f)
    assert pipe.transfer(request(1, 11, 1, 2 if controller else 1)) == b""
    cpu.mem_map(0x4000a000, 0x1000)
    callback = pack("<I", 0x80f1) if controller else read(cpu, 0x86bc, 4)
    cpu.mem_write(STATE + 0x24, callback)
    cpu.mem_write(GAIN + 2, pack("<hh", 8192, 8192))
    return pipe


def measure(stock, input_rate, milliseconds, *, master_return=False, capture_ssi0=False,
            capture_before_gain=False, coalesce_at_ms=None, capture_48khz=False, late_master_return=False,
            ready_master_return=False, observe_master_return=False):
    application = build_application(stock, master_return=master_return,
                                    capture_before_gain=capture_before_gain, capture_ssi0=capture_ssi0,
                                    capture_48khz=capture_48khz, late_master_return=late_master_return,
                                    ready_master_return=ready_master_return,
                                    observe_master_return=observe_master_return)
    pipe = prepare_capture(stock, application, capture_48khz=capture_48khz)
    cpu = pipe.cpu
    rom_dma_table, read_dma_mode = 0x01000600, 0x01000700
    cpu.mem_write(0x01000054, pack("<I", rom_dma_table))
    cpu.mem_write(rom_dma_table + 0x40, pack("<I", read_dma_mode | 1))
    cpu.mem_write(read_dma_mode, b"\x70\x47")
    completed = set()

    def dma_mode(cpu, _address, _size, _data):
        cpu.reg_write(UC_ARM_REG_R0, 0 if cpu.reg_read(UC_ARM_REG_R0) in completed else 3)

    cpu.hook_add(UC_HOOK_CODE, dma_mode, begin=read_dma_mode, end=read_dma_mode)
    packet_sizes = Counter()
    discontinuities = []
    missing_packets = 0
    previous = None
    prepared = 0
    local_audio = sha256()
    left_base, right_base = (400000, 600000) if capture_ssi0 else (0, 200000)
    for ms in range(1, milliseconds + 1):
        while (prepared + 1) * 4 * 1000 <= ms * input_rate:
            channel, rx_ssi2, rx_ssi0, _, _ = DMA_BANKS[prepared % 2]
            completed.add(channel)
            frames = range(1 + 4 * prepared, 5 + 4 * prepared)
            cpu.mem_write(STATE + rx_ssi2, ssi_words(channel for n in frames for channel in (n, n + 200000)))
            cpu.mem_write(STATE + rx_ssi0, ssi_words(channel for n in frames for channel in (n + 400000, n + 600000)))
            prepared += 1
            if ms == coalesce_at_ms and len(completed) == 1 and (prepared + 1) * 4 * 1000 <= ms * input_rate:
                coalesce_at_ms = None  # Delay service once, until the next bank also completes.
                continue
            pipe.service(ISR)
            completed.clear()
            local_audio.update(read(cpu, OUTPUT, 64))
        pipe.registers[EP3_CSR] &= ~1
        cpu.mem_write(DMA_CHANNEL_ENABLE, bytes(4))
        pipe.interrupt(bus_status=USB_SOF)
        if not int.from_bytes(read(cpu, DMA_CHANNEL_ENABLE, 4), "little") & (1 << 28):
            missing_packets += 1
            continue
        source, destination, control = unpack("<III", read(cpu, USB_TX_DMA, 12))
        length = ((control >> 4) & 0x3ff) + 1
        assert destination == USB_TX_FIFO and length % 6 == 0
        payload = read(cpu, source - length + 1, length)
        left = []
        for offset in range(0, length, 6):
            first = int.from_bytes(payload[offset:offset + 3], "little") - left_base
            second = int.from_bytes(payload[offset + 3:offset + 6], "little") - right_base
            assert first == second and 1 <= first <= 4 * prepared, (ms, first, second)
            left.append(first)
        if previous is not None and left[0] != previous + 1:
            discontinuities.append((ms, previous, left[0]))
        discontinuities.extend((ms, first, second) for first, second in zip(left, left[1:])
                               if second != first + 1)
        previous = left[-1]
        packet_sizes[len(left)] += 1
        pipe.service(0x8ac4)
    return packet_sizes, missing_packets, discontinuities, local_audio.digest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vsb", type=Path)
    parser.add_argument("--milliseconds", type=int, default=1000)
    parser.add_argument("--input-rate", type=int, default=44100)
    parser.add_argument("--master-return", action="store_true")
    parser.add_argument("--capture-before-gain", action="store_true")
    parser.add_argument("--capture-48khz", action="store_true")
    variants = parser.add_mutually_exclusive_group()
    variants.add_argument("--late-master-return", action="store_true")
    variants.add_argument("--ready-master-return", action="store_true")
    parser.add_argument("--observe-master-return", action="store_true")
    parser.add_argument("--compare-ssi-inputs", action="store_true")
    parser.add_argument("--coalesce-at-ms", type=int, help="Delay servicing one DMA receive bank")
    args = parser.parse_args()
    if (args.late_master_return or args.ready_master_return) and (
            args.master_return or args.compare_ssi_inputs or not (args.capture_before_gain and args.capture_48khz)):
        parser.error("The late and readiness-controlled variants require pre-gain 48 kHz SSI2 capture")
    if args.observe_master_return and not args.ready_master_return:
        parser.error("--observe-master-return requires --ready-master-return")
    vsb = args.vsb.read_bytes()
    assert sha256(vsb).hexdigest() == VSB_SHA
    options = dict(master_return=args.master_return,
                   capture_before_gain=args.capture_before_gain or args.compare_ssi_inputs,
                   coalesce_at_ms=args.coalesce_at_ms, capture_48khz=args.capture_48khz,
                   late_master_return=args.late_master_return, ready_master_return=args.ready_master_return,
                   observe_master_return=args.observe_master_return)
    result = measure(vsb[256:], args.input_rate, args.milliseconds, **options)
    sizes, missing, gaps, _ = result
    if args.compare_ssi_inputs:
        other = measure(vsb[256:], args.input_rate, args.milliseconds, capture_ssi0=True, **options)
        assert result == other
        assert sum(sizes.values()) > 0
        print("Both distinct SSI stereo pairs reached USB in separate emulated runs.")
        print("Both runs had identical local PCM, USB packet sizes and discontinuities.")
    sustained = [gap for gap in gaps if gap[0] > 20]
    print(f"{args.input_rate} Hz SSI, {args.milliseconds} USB frames: "
          f"packet sizes {dict(sorted(sizes.items()))}, missing {missing}")
    print(f"Sample discontinuities: {len(gaps)}, after the initial 20 ms: {len(sustained)}")
    print(f"First discontinuities (ms, previous, next): {gaps[:5]}")
