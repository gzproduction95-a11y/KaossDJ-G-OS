"""Exercise a RAM-only Cortex-M4 trace mailbox through the stock UART IRQ and poller."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack
from subprocess import run
from tempfile import TemporaryDirectory

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

from check_dsp_trace_transfer import fixture_message
from check_recording import HERE, MODE, VSB_SHA, assemble, read
from check_return_mode_matrix import AudioLink
from dsp_trace_transfer import parse_message
from firmware_layout import thumb_branch

SITE = 0xb988
STOCK = 0xb6b8
VENEER = 0x12000   # Simulation-only page outside the factory 1.06 application.
CODE = 0x20005500  # Simulation-only RAM. No production allocation implied.
MAILBOX = 0x20005400
MAGIC = 0x4b445258
HEADER = 36
MAILBOX_BYTES = 116


def compile_receiver(address=MAILBOX):
    with TemporaryDirectory() as tmp:
        asm = Path(tmp) / "trace-uart.S"
        run(["clang", "--target=armv7em-none-eabi", "-mthumb", "-mcpu=cortex-m4",
             "-Oz", "-std=c11", "-ffreestanding", "-fno-builtin", "-fno-jump-tables",
             "-Wall", "-Wextra", "-Werror", f"-DTRACE_MAILBOX_ADDRESS={address:#x}",
             "-S", str(HERE / "trace_uart_mailbox.c"), "-o", str(asm)], check=True)
        return assemble(asm)


class SimulatedReceiver:
    def __init__(self, application, code=None, *, mode=0, armed=True):
        self.link = AudioLink(application)
        self.cpu = self.link.cpu
        self.cpu.mem_write(MODE, bytes([mode]))
        self.cpu.mem_write(MAILBOX - 8, bytes([0xa5]) * 8)
        self.cpu.mem_write(MAILBOX + MAILBOX_BYTES, bytes([0x5a]) * 8)
        self.cpu.mem_write(MAILBOX, pack("<I", MAGIC if armed else 0))
        if code is not None:
            assert read(self.cpu, SITE, 4) == thumb_branch(SITE, STOCK, link=True)
            self.cpu.mem_map(VENEER, 0x1000)
            self.cpu.mem_write(VENEER, bytes.fromhex("df f8 00 f0") + pack("<I", CODE | 1))
            self.cpu.mem_write(CODE, code)
            self.cpu.mem_write(SITE, thumb_branch(SITE, VENEER, link=True))
        self.parsed = []
        self.events = []
        self.replies = []
        self.cpu.hook_add(UC_HOOK_CODE, self.observe_entry, begin=STOCK, end=STOCK)
        self.cpu.hook_add(UC_HOOK_CODE, self.observe_entry, begin=0x7780, end=0x7780)
        self.cpu.hook_add(UC_HOOK_CODE, self.observe_entry, begin=0xb50c, end=0xb50c)

    def observe_entry(self, cpu, address, _size, _user):
        r0 = cpu.reg_read(UC_ARM_REG_R0)
        if address == STOCK:
            self.parsed.append((r0, cpu.reg_read(UC_ARM_REG_R1), cpu.reg_read(UC_ARM_REG_R2)))
        elif address == 0x7780:
            self.events.append(r0)
        else:
            self.replies.append(read(cpu, r0, cpu.reg_read(UC_ARM_REG_R1)))

    def feed(self, wire, source=2):
        if source == 1:
            # Host-to-device USB MIDI has already populated the byte queue in this fixture.
            # Stock B996 drains UART first, then B480 and B9A8 consume the USB queue.
            queue, storage, capacity = 0x20002af4, 0x20005000, 256
            assert len(wire) < capacity
            self.cpu.mem_write(storage, wire)
            self.cpu.mem_write(queue, pack("<4HI", 0, len(wire), capacity, 0, storage))
            self.link.pipe.service(0xb996)
            assert read(self.cpu, queue, 4) == pack("<2H", len(wire), len(wire))
            return
        for start in range(0, len(wire), 13):
            self.link.feed(wire[start:start + 13], source)
        assert read(self.cpu, MAILBOX - 8, 8) == bytes([0xa5]) * 8
        assert read(self.cpu, MAILBOX + MAILBOX_BYTES, 8) == bytes([0x5a]) * 8

    def header(self):
        return unpack("<9I", read(self.cpu, MAILBOX, HEADER))

    def pending(self):
        _, pub, ack, n, *_ = self.header()
        if pub == ack:
            return None
        assert 25 <= n <= 39
        return read(self.cpu, MAILBOX + HEADER, n)

    def ack(self):
        assert self.pending() is not None
        self.cpu.mem_write(MAILBOX + 8, pack("<I", self.header()[1]))


def check(application):
    code = compile_receiver()
    a = fixture_message(0x234, 7, 23138, bytes(range(247, 255)))
    b = fixture_message(0x234, 15, 23138, bytes(range(14)))
    start = bytes.fromhex("b0 70 00 90 30 28 31 29 80 30 00")
    end = bytes.fromhex("b1 14 2d b7 22 39")
    realtime = a[:16] + bytes.fromhex("f8 fe") + a[16:]
    foreign = bytes.fromhex("f0 42 21 78 7f 72 7f 01 02 00 f7")
    ordinary = start + foreign + end
    mixed = start + foreign + realtime + end
    for mode, arm in ((0, True), (0, False), (1, True)):
        vanilla = SimulatedReceiver(application, mode=mode)
        subject = SimulatedReceiver(application, code, mode=mode, armed=arm)
        vanilla.feed(mixed)
        subject.feed(mixed)
        assert subject.parsed == vanilla.parsed
        assert all(p == 0x20002aec and src == 2 for p, _, src in subject.parsed)
        assert bytes(b for _, b, _ in subject.parsed) == mixed
        assert subject.events == vanilla.events and len(subject.events) >= 5
        assert subject.link.wire == vanilla.link.wire == bytes([0xb6, 0x70, 0 if mode else 0x7f])
        reference = SimulatedReceiver(application, mode=mode)
        reference.feed(ordinary)
        assert reference.events == subject.events and reference.link.wire == subject.link.wire
        assert subject.pending() == (a if not mode and arm else None)
        request = bytes.fromhex("f0 42 40 00 01 28 00 1d 1a 00 f7")
        before = read(subject.cpu, MAILBOX, MAILBOX_BYTES)
        subject.feed(b, source=1)
        vanilla.feed(b, source=1)
        subject.feed(request, source=1)
        vanilla.feed(request, source=1)
        assert subject.replies == vanilla.replies and len(subject.replies) == 1
        assert subject.parsed == vanilla.parsed
        assert subject.parsed[-len(request):] == [(0x20002af0, v, 1) for v in request]
        assert read(subject.cpu, MAILBOX, MAILBOX_BYTES) == before
        if mode or not arm:
            assert not any(before[4:])

    rx = SimulatedReceiver(application, code)
    dup_conflict = fixture_message(0x234, 7, 23138, bytes(range(246, 254)))
    size_conflict = fixture_message(0x234, 7, 23139, bytes(range(247, 255)))
    for message in (a, a, dup_conflict, size_conflict, b):
        rx.feed(message)
        assert rx.pending() == a
    assert rx.header()[4:8] == (1, 1, 0, 2)
    rx.ack()
    assert rx.pending() is None
    rx.feed(b)
    assert rx.pending() == b
    rx.ack()
    rx.feed(a)
    assert rx.pending() == a  # A specifically requested offset can be sent again.
    rx.ack()

    def at(frame, idx, value, *, repair=True):
        updated = bytearray(frame)
        updated[idx] = value
        if repair:
            updated[-3] = -sum(updated[7:-3]) & 127
        return bytes(updated)

    # Corrupt checksum, zero/excess count, overrun the declared total, bad terminator,
    # unused high bits with a valid checksum, wrong packed length, overflow, status interruption.
    short = fixture_message(1, 0, 1, b"\xe1")
    bad = (at(a, -3, a[-3] ^ 1, repair=False), at(a, 19, 0), at(a, 19, 15),
           fixture_message(1, 0x1ffffd, 0x1fffff, b"123"), at(a, -2, 1),
           at(a, 28, 2), at(short, 20, 2), at(a, 19, 9), a[:-1] + bytes(40) + b"\xf7",
           a[:20] + b"\xb0\x70\x00", a[:14] + foreign)
    for i, frame in enumerate(bad, start=1):
        rx.feed(frame)
        assert rx.pending() is None and rx.header()[6] == i, (i, rx.header())
    for size in range(1, 15):
        raw = bytes(255 - j for j in range(size))
        frame = fixture_message(0x3fff, 0x1fffff - size, 0x1fffff, raw)
        # Deliberately separate F7 from the preceding data across IRQs.
        rx.feed(frame[:-1])
        assert rx.pending() is None
        rx.feed(frame[-1:])
        assert rx.pending() == frame and parse_message(rx.pending()).data == raw
        rx.ack()
    rx.cpu.mem_write(MAILBOX + 4, pack("<2I", 0xffffffff, 0xffffffff))
    rx.feed(b)
    assert rx.pending() == b and rx.header()[1:3] == (0, 0xffffffff)
    rx.ack()
    assert rx.pending() is None
    print(f"{len(code)} bytes of target code, {MAILBOX_BYTES} bytes of mailbox, original UART IRQ and parser.")
    print("All 14 lengths; high bits; realtime; busy, retransmit, duplicates, conflicts, 11 bad frames and generation wrap passed.")
    print("Original parser arguments, event order, handshake and USB query matched stock in both modes; USB input bypassed the mailbox.")


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("vsb", type=Path)
    image = p.parse_args().vsb.read_bytes()
    assert sha256(image).hexdigest() == VSB_SHA
    check(image[256:])
