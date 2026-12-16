"""Check the native boot and bridge sequence around the late return request."""

import argparse
from hashlib import sha256
from pathlib import Path
from struct import pack

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R4, UC_ARM_REG_R5

from check_ep0 import CONFIGURED, ControlPipe, request
from check_integrated import BOOT_PINS, board_ready
from check_master_return import SOURCE_COMMAND, trace_control_update
from check_recording import MODE, RATE_REQUEST, STATE, VSB_SHA, read, return_from_boundary
from check_return_mode_matrix import AudioLink
from firmware_layout import build_application
from read_spi_diagnostic import read_return_status

BOOT_TICK = 0xbef0
BRIDGE_TICK = 0xbff0
BOOT_STATE = 0x20002acc
BOOT_COUNTER = BOOT_STATE + 12
BRIDGE_SEQUENCE = BOOT_STATE + 16
RETURN_SENT = BOOT_STATE + 9
TIMER_COUNT = 0x20004364
STANDALONE_SWITCH = b"\xb6\x52\x40"


def trace_boot(application, *, mode, peer_ready, busy_at_milestone=False, delayed_handshake=False):
    pipe = ControlPipe(application)
    cpu = pipe.cpu
    pipe.service(0x77b8)  # Build the original control tables.
    cpu.mem_write(MODE, bytes([mode]))
    if peer_ready:
        board_ready(pipe, 0 if mode else 0x7f)
    messages = []

    def observe_uart(cpu, address, size, data):
        messages.append(read(cpu, cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_R1)))
        return_from_boundary(cpu, address, size, data)

    uart_hook = cpu.hook_add(UC_HOOK_CODE, observe_uart, begin=0xc7a2, end=0xc7a2)
    # Suppress hardware GPIO, SSI restarts and panel I/O at their native call boundaries.
    for address in (0x8150, 0x84c8, 0xb50c, 0xd5b2, 0xde98, 0xdeac, 0xdec0):
        cpu.hook_add(UC_HOOK_CODE, return_from_boundary, begin=address, end=address)

    def milestone(tick):
        cpu.mem_write(BOOT_COUNTER, pack("<I", tick))
        pipe.service(BOOT_TICK)

    milestone(3000)
    after_control_setup = len(messages)
    # Exercise reconfiguration from a differing previous mode.
    cpu.mem_write(BOOT_STATE + 4, bytes([mode ^ 1]))
    milestone(4000)
    for _ in range(100):
        pipe.service(BRIDGE_TICK)
    assert read(cpu, BRIDGE_SEQUENCE, 4) == bytes(4)
    after_bridge = len(messages)
    if busy_at_milestone:
        cpu.mem_write(BRIDGE_SEQUENCE, pack("<I", 0xfcfc))
    milestone(4500)
    assert read(cpu, BOOT_STATE, 1) == b"\1"
    assert read(cpu, MODE, 1) == bytes([mode])
    if delayed_handshake:
        assert not peer_ready
        cpu.hook_del(uart_hook)
        board_ready(pipe, 0 if mode else 0x7f)
        cpu.hook_add(UC_HOOK_CODE, observe_uart, begin=0xc7a2, end=0xc7a2)
    milestone(4501)
    return messages[:after_control_setup], messages[after_control_setup:after_bridge], messages[after_bridge:]


def test(stock):
    candidate = build_application(stock, late_master_return=True, capture_before_gain=True,
                                  capture_48khz=True)
    early_variant = build_application(stock, master_return=True, capture_before_gain=True,
                                      capture_ssi0=True, capture_48khz=True)
    options = dict(mode=0, peer_ready=True)
    factory = trace_boot(stock, **options)
    early = trace_boot(early_variant, **options)
    late = trace_boot(candidate, **options)
    assert SOURCE_COMMAND in early[0], early
    assert STANDALONE_SWITCH in late[1], late
    assert all(message[:2] != SOURCE_COMMAND[:2] for group in factory for message in group)
    assert late == (factory[0], factory[1], factory[2] + [SOURCE_COMMAND]), late
    for options in (dict(mode=0, peer_ready=False),
                    dict(mode=0, peer_ready=False, delayed_handshake=True),
                    dict(mode=0, peer_ready=True, busy_at_milestone=True),
                    dict(mode=1, peer_ready=True)):
        assert trace_boot(candidate, **options) == trace_boot(stock, **options)
    for caller in ((0x74be, 0x74d0, UC_ARM_REG_R4), (0x7acc, 0x7b0a, UC_ARM_REG_R5)):
        for mode, flag in ((0, 0), (1, 0), (1, 1)):
            assert trace_control_update(candidate, caller, mode, flag) == trace_control_update(stock, caller, mode, flag)
    print("Boot trace: native Standalone setup and clock restart, then one B6 71 00 at tick 4500.")
    print("Controller, missing handshake and busy bridge match the factory UART trace.")
    print("Completing the peer handshake after tick 4500 does not reissue the trial command.")
    print("External audio-board response and its PCM routing are outside the model.")


def trace_readiness(application, *, mode, handshake_tick, bridge_tick, observe=False,
                    configuration_tick=None, stream_actions=(), effect_return=False):
    link = AudioLink(application)
    pipe, cpu = link.pipe, link.cpu
    cpu.mem_write(MODE, bytes([mode]))
    cpu.mem_write(BOOT_PINS, pack("<I", mode << 3))
    pipe.service(0x77b8)
    cpu.mem_write(MODE, bytes([mode]))
    if effect_return:
        assert mode == 1
        cpu.mem_write(MODE + 0x0c, b"\1")
    assert read(cpu, RETURN_SENT, 1) == b"\0"
    if observe:
        assert pipe.transfer(request(0xc0, 0xa2, length=1)) == (None if mode else b"\0")
        for invalid in (
            request(0x40, 0xa2, length=1), request(0xc1, 0xa2, length=1),
            request(0xc0, 0xa1, length=1), request(0xc0, 0xa2), request(0xc0, 0xa2, length=2),
            request(0xc0, 0xa2, value=1, length=1), request(0xc0, 0xa2, index=1, length=1),
        ):
            assert pipe.transfer(invalid) is None, invalid.hex()
    latch_writes = []
    stock_steps = []

    def watch_latch(_cpu, _access, address, size, value, _context):
        latch_writes.append((address, size, value))

    def watch_stock(_cpu, _address, _size, _context):
        stock_steps.append(True)

    cpu.hook_add(UC_HOOK_MEM_WRITE, watch_latch, begin=RETURN_SENT, end=RETURN_SENT)
    cpu.hook_add(UC_HOOK_CODE, watch_stock, begin=0x7b20, end=0x7b20)
    for address in (0x8150, 0x84c8, 0xa818, 0xb50c, 0xd5b2, 0xde98, 0xdeac, 0xdec0):
        cpu.hook_add(UC_HOOK_CODE, return_from_boundary, begin=address, end=address)

    cpu.mem_write(BOOT_COUNTER, bytes(4))
    pipe.service(BOOT_TICK)
    cpu.mem_write(BOOT_COUNTER, pack("<I", 3000))
    pipe.service(BOOT_TICK)
    cpu.mem_write(BOOT_STATE + 4, bytes([mode]))
    for _ in range(128):
        pipe.service(BRIDGE_TICK)
    assert read(cpu, BRIDGE_SEQUENCE, 4) == bytes(4)
    source_at = []
    pipe.service(0xc042)  # Establish the scheduler's starting time.
    for tick in range(4480, 4600):
        if tick == bridge_tick:
            cpu.mem_write(BOOT_STATE + 4, bytes([mode ^ 1]))
            cpu.mem_write(BOOT_COUNTER, pack("<I", 4000))
            pipe.service(BOOT_TICK)
            pipe.service(BRIDGE_TICK)
            assert read(cpu, BRIDGE_SEQUENCE, 4) != bytes(4)
        if tick == 4500:
            cpu.mem_write(BOOT_COUNTER, pack("<I", 4500))
        if tick == handshake_tick:
            link.feed(b"\xb0\x70\x00", source=2)
        before = len(link.wire)
        if tick == configuration_tick:
            assert pipe.transfer(request(0, 9, 1)) == b""  # SET_CONFIGURATION
            assert read(cpu, CONFIGURED, 1) == b"\1"
            assert read(cpu, STATE + 8, 2) == bytes(2)
        for when, stream, alternate in stream_actions:
            if tick != when:
                continue
            assert read(cpu, CONFIGURED, 1) == b"\1"
            assert stream == "record" or (mode == 1 and stream == "play")
            interface = 2 if mode and stream == "record" else 1
            assert pipe.transfer(request(1, 11, alternate, interface)) == b""
            active = STATE + (9 if stream == "record" else 8)
            assert read(cpu, active, 1) == bytes([bool(alternate)])
            if alternate:
                assert read(cpu, RATE_REQUEST, 1) == bytes([int(not mode or alternate == 2)])
        cpu.mem_write(TIMER_COUNT, pack("<I", 4 * (tick - 4479)))
        pipe.service(0xc042)
        output = bytes(link.wire[before:])
        if SOURCE_COMMAND in output:
            assert read(cpu, BRIDGE_SEQUENCE, 4) == bytes(4)
            source_at.append(tick)
        if observe and tick in (4500, 4511, 4581, 4599):
            if mode:
                assert pipe.transfer(request(0xc0, 0xa2, length=1)) is None
            else:
                queued = read_return_status(lambda *args: pipe.transfer(request(*args)))
                assert queued == bool(source_at), (tick, queued)
    assert len(stock_steps) == 120
    return bytes(link.wire), source_at, latch_writes


def test_readiness_variant(stock):
    options = dict(capture_before_gain=True, capture_48khz=True)
    candidate = build_application(stock, ready_master_return=True, **options)
    observed = build_application(stock, ready_master_return=True, observe_master_return=True, **options)
    late = build_application(stock, late_master_return=True, **options)
    for name, handshake, bridge, send_at in (
        ("both ready at 4500", 4481, None, 4500),
        ("handshake late", 4511, None, 4511),
        ("bridge busy at 4500", 4481, 4499, None),
        ("no handshake", None, None, None),
    ):
        arguments = dict(mode=0, handshake_tick=handshake, bridge_tick=bridge)
        original, stock_times, stock_latch = trace_readiness(stock, **arguments)
        previous, previous_times, _ = trace_readiness(late, **arguments)
        current, current_times, current_latch = trace_readiness(candidate, **arguments)
        assert trace_readiness(observed, **arguments, observe=True) == (current, current_times, current_latch)
        assert not stock_times and not stock_latch
        if handshake is None:
            assert not current_times and not current_latch
        else:
            assert len(current_times) == 1 and current_latch == [(RETURN_SENT, 1, 1)]
            if send_at is not None:
                assert current_times == [send_at], (name, current_times)
            else:
                assert current_times[0] > 4500, (name, current_times)
        assert current.replace(SOURCE_COMMAND, b"") == original
        assert previous.replace(SOURCE_COMMAND, b"") == original
        print(f"{name}: stock {stock_times}, tick-only {previous_times}, ready-gated {current_times}")
    arguments = dict(mode=1, handshake_tick=4481, bridge_tick=None)
    assert trace_readiness(candidate, **arguments) == trace_readiness(stock, **arguments)
    assert trace_readiness(observed, **arguments, observe=True) == trace_readiness(stock, **arguments)
    print("Controller's UART stream and the native post-bridge task matched stock.")
    print("Standalone USB reports the return latch before and after the native sender. Controller rejects this request.")

    compare_host_attachment(stock, observed)


def compare_host_attachment(stock, observed):
    arguments = dict(handshake_tick=4481, bridge_tick=None)
    commands = (0x52, 0x5a, 0x70, 0x71)
    for name, firmware, mode, effects, expected in (
        ("Factory Controller", stock, 1, False, ("52 00", "52 7f", "70 00", "71 01", "5a 01")),
        ("Factory Audio Return", stock, 1, True, ("52 00", "52 7f", "70 00", "71 00", "5a 01")),
        ("Standalone trial", observed, 0, False, ("5a 01", "70 7f", "71 00")),
    ):
        for capture_tick in (4490, 4520):
            wire, issued, _ = trace_readiness(firmware, mode=mode, effect_return=effects,
                                              configuration_tick=4485,
                                              stream_actions=[(capture_tick, "record", 2 if mode else 1)],
                                              **arguments)
            steps = [wire[i:i + 3].hex(" ") for i in range(len(wire) - 2)
                     if wire[i] == 0xb6 and wire[i + 1] in commands]
            assert steps == [f"b6 {message}" for message in expected], (name, steps)
            expected_ticks = [4500] if mode == 0 else ([capture_tick] if effects else [])
            assert issued == expected_ticks, (name, capture_tick, issued)
            print(f"{name}, capture at {capture_tick}: {steps}; B6 71 00 after boot setup at {issued}")

    for label, actions, expected_ticks in (
        ("configured, idle", (), []),
        ("idle alternate", ((4490, "record", 0),), []),
        ("play only", ((4492, "play", 2),), [4492]),
        ("play then record", ((4492, "play", 2), (4520, "record", 2)), [4492]),
        ("record then play", ((4492, "record", 2), (4520, "play", 2)), [4492]),
        ("record at 44.1 kHz", ((4492, "record", 1),), [4492]),
        ("record, stop, reopen", ((4492, "record", 2), (4520, "record", 0), (4550, "record", 2)), [4492, 4550]),
        ("reopen with playback active", ((4492, "play", 2), (4505, "record", 2),
                                         (4520, "record", 0), (4550, "record", 2)), [4492]),
    ):
        wire, issued, _ = trace_readiness(stock, mode=1, effect_return=True,
                                         configuration_tick=4485, stream_actions=actions, **arguments)
        assert issued == expected_ticks and wire.count(SOURCE_COMMAND) == len(expected_ticks), (label, issued)
        print(f"Factory Audio Return, {label}: B6 71 00 at {issued}; count {wire.count(SOURCE_COMMAND)}")

    for actions in ((), ((4492, "record", 1), (4520, "record", 0), (4550, "record", 1))):
        wire, issued, _ = trace_readiness(observed, mode=0, configuration_tick=4485,
                                         stream_actions=actions, **arguments)
        assert issued == [4500] and wire.count(SOURCE_COMMAND) == 1
    print("The installed Standalone trial submitted once at boot readiness both idle and across a capture restart.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vsb", type=Path)
    args = parser.parse_args()
    vsb = args.vsb.read_bytes()
    assert sha256(vsb).hexdigest() == VSB_SHA
    test(vsb[256:])
    test_readiness_variant(vsb[256:])
