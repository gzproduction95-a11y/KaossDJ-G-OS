"""Exercise the simulated UART-to-USB path with the 48 kHz profile and real 1.06 USB handlers."""
import argparse
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack_from

from build_spi_diagnostic import SETUP_HOOK
from capture_profile import capture_configuration
from check_ep0 import CONFIGURED, enumerate_device, request
from check_integrated import BOOT_PINS
from check_recording import HERE, MODE, VSB_SHA, assemble, read
from check_trace_uart_mailbox import (
    MAGIC, MAILBOX, MAILBOX_BYTES, SimulatedReceiver, compile_receiver,
)
from dsp_trace_transfer import FrozenTrace, parse_message, sysex_messages
from firmware_layout import USB_CODE, build_application, thumb_branch

# Both are simulation-only. The code is outside the factory image, and the
# scratch area is deliberately separate from the UART observer and payload.
HANDLER = 0x13000
SCRATCH = 0x20005800
SNAPSHOT = request(0xc0, 0xd4, length=47)


def ack(generation):
    return request(0xc0, 0xd5, generation & 0xffff, generation >> 16, length=4)


def install_trace_endpoint(cpu, *, attach=True):
    code = assemble("trace_mailbox_ep0.S", (f"TRACE_MAILBOX={MAILBOX:#x}",
                    f"TRACE_SCRATCH={SCRATCH:#x}", f"TRACE_NEXT={USB_CODE | 1:#x}"))
    if attach:
        assert read(cpu, SETUP_HOOK, 4) == thumb_branch(SETUP_HOOK, USB_CODE)
    cpu.mem_map(HANDLER, 4096)
    cpu.mem_write(HANDLER, code)
    if attach:
        cpu.mem_write(SETUP_HOOK, thumb_branch(SETUP_HOOK, HANDLER))
    cpu.mem_write(SCRATCH - 4, b"LEFT")
    cpu.mem_write(SCRATCH + 47, b"RGHT")
    return HANDLER


def check(stock, wire, descriptor=None, payload=None):
    application = build_application(stock, capture_before_gain=True, capture_48khz=True)
    receiver = SimulatedReceiver(application, compile_receiver())
    pipe = receiver.link.pipe
    cpu = pipe.cpu
    install_trace_endpoint(cpu)
    # Unconfigured requests and any request in the original Controller profile
    # cannot release or inspect the mailbox, even when its magic is set.
    assert pipe.transfer(SNAPSHOT) is None
    enumerate_device(pipe, capture_configuration(stock, stock_alternate=2))
    assert pipe.transfer(SNAPSHOT) == bytes(8)
    assert pipe.transfer(request(0x81, 10, index=1, length=1)) == bytes(1)
    assert pipe.transfer(request(1, 11, 1, 1)) == b""
    assert pipe.transfer(request(0x81, 10, index=1, length=1)) == bytes([1])
    assert pipe.transfer(request(1, 11, 0, 1)) == b""
    for address, disabled, enabled in [(MODE, b"\x01", b"\x00"),
                                       (BOOT_PINS, b"\x08", b"\x00"),
                                       (MAILBOX, bytes(4), pack("<I", MAGIC))]:
        cpu.mem_write(address, disabled)
        assert pipe.transfer(SNAPSHOT) is None and pipe.transfer(ack(0)) is None
        cpu.mem_write(address, enabled)
    for invalid in [request(0xc0, 0xd4, value=1, length=47),
                    request(0xc0, 0xd4, index=1, length=47),
                    request(0xc0, 0xd4, length=48), request(0xc0, 0xd5, length=3)]:
        assert pipe.transfer(invalid) is None

    frames = list(sysex_messages(wire))
    assert len(frames) >= 2
    first = parse_message(frames[0])
    result = FrozenTrace(first.session, first.total)
    cpu.mem_write(MAILBOX + 4, pack("<2I", 0xfffffffe, 0xfffffffe))
    previous = 0xfffffffe
    for i, frame in enumerate(frames):
        receiver.feed(frame)
        if i == 0:
            receiver.feed(frame)
            receiver.feed(frames[1])  # Simulate the producer getting ahead.
            assert receiver.header()[4:6] == (1, 1)
        before = read(cpu, MAILBOX, MAILBOX_BYTES)
        response = pipe.transfer(SNAPSHOT)
        generation, length = unpack_from("<2I", response)
        assert generation == (previous + 1) % (1 << 32) and length == len(frame)
        assert response[8:] == frame
        if i < 2:
            assert pipe.transfer(SNAPSHOT) == response
            assert pipe.transfer(ack(previous)) is None
        assert read(cpu, MAILBOX, MAILBOX_BYTES) == before
        result.add(parse_message(response[8:]))
        assert pipe.transfer(ack(generation)) == pack("<I", generation)
        if i < 2:
            assert pipe.transfer(ack(generation)) == pack("<I", generation)
            assert pipe.transfer(SNAPSHOT) == pack("<2I", generation, 0)
        previous = generation
    received_desc, received_payload = result.finish()
    if descriptor is not None:
        assert (received_desc, received_payload) == (descriptor, payload)
    assert read(cpu, SCRATCH - 4, 4) == b"LEFT" and read(cpu, SCRATCH + 47, 4) == b"RGHT"
    assert read(cpu, CONFIGURED, 1) == b"\x01"
    print(f"{len(frames)} fragments from UART IRQ through stock EP0 FIFO; {len(received_payload)} PCM bytes.")
    print(f"Source session {first.session}; PCM SHA256 {sha256(received_payload).hexdigest()}.")
    print("Read retry, stale/duplicate acknowledgement, generation wrap, Controller gates and recording alts passed.")
    return received_desc, received_payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wire", type=Path, help="native DSP frames recorded in the simulator")
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--capture-dir", type=Path, help="compare every byte against a native sampler fixture")
    inputs.add_argument("--observer-object", type=Path, help="compare with the native observer's descriptor, PCM and guard")
    args = parser.parse_args()
    original = (HERE.parent / "official" / "KaossDJ_v0106.vsb").read_bytes()
    assert sha256(original).hexdigest() == VSB_SHA
    source = []
    if args.capture_dir:
        source = [(args.capture_dir / name).read_bytes() for name in
                  ("simulated-descriptor.bin", "simulated-payload.bin")]
    elif args.observer_object:
        record = args.observer_object.read_bytes()
        source = [record[:12], record[12:-4]]
    check(original[256:], args.wire.read_bytes(), *source)
