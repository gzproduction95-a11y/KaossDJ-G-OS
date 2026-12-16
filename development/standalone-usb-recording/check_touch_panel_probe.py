"""Run the patched Thumb scheduler and real USB EP0 code against synthetic I²C frames."""

from hashlib import sha256
from pathlib import Path
from struct import pack, unpack
from sys import argv
from zipfile import ZipFile

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

from build_spi_diagnostic import standalone_chord
from build_touch_panel_probe import PANEL_RAM, STOCK, build
from capture_profile import descriptors
from capture_touch_panel import Reader, decode, summarize
from check_ep0 import ControlPipe, enumerate_device, request
from check_integrated import test_control_table, test_update_entry
from check_readback_ipl_receiver import BOOT_SHA, IPL_PAGE, PACKET, PAGE, START, boot_choice, replay
from check_recording import MODE, read, return_from_boundary
from check_spi_diagnostic import test_controller_support
from firmware_layout import DELTA, table_delta

PANEL = 0x20001B9C
CONFIG_POINTER = 0xF940
STOCK_FRAME = bytes((1, 2, 41, 82, 126, 0, 0, 0))
EXTRA = bytes.fromhex("a3 12 55 8c f0 0a")


def probe(pipe, value=0, *, length=None, kind=0xC0, index=0x5044):
    count = (4 if value == 0 else 24) if length is None else length
    return pipe.transfer(request(kind, 0xE6, value, index, count))


def stock_configuration(app):
    address, = unpack("<I", app[CONFIG_POINTER - 0x5000:CONFIG_POINTER - 0x5000 + 4])
    start = address - 0x5000
    length, = unpack("<H", app[start + 2:start + 4])
    result = app[start:start + length]
    assert list(descriptors(result))
    return result


def test(vsb):
    original = STOCK.read_bytes()[256:]
    app = vsb[256:]
    test_control_table(original, app)
    test_update_entry(original, app)
    test_controller_support(original, app, keys=standalone_chord(original))
    pipe = ControlPipe(app)
    cpu = pipe.cpu
    enumerate_device(pipe, stock_configuration(original))
    assert probe(pipe) is None   # Stock Standalone mode byte is zero.
    cpu.mem_write(MODE, b"\1")
    assert probe(pipe) == b"KTP1"
    for value, count in ((0, 0), (0, 24), (7, 24), (9, 24), (15, 24), (14, 23), (14, 25)):
        assert probe(pipe, value, length=count) is None, (value, count)
    assert probe(pipe, 14, kind=0x40) is None
    assert probe(pipe, 14, index=0) is None
    assert read(cpu, PANEL_RAM, 28) == bytes(28)
    assert probe(pipe, 0) == b"KTP1"

    current_input = STOCK_FRAME + EXTRA
    setup_tail = bytes.fromhex("1a 2b 3c 4d 5e 6f")
    cpu.mem_write(PANEL + 0x28, setup_tail)
    error = 0
    transactions = []
    events = []

    def register(reg):
        return cpu.reg_read(reg)

    def panel_write(cpu, addr, size, data):
        device = register(UC_ARM_REG_R0)
        start = register(UC_ARM_REG_R1)
        transactions.append(("select register", device, read(cpu, start, 1)))
        return_from_boundary(cpu, addr, size, data)

    def panel_read(cpu, addr, size, data):
        device, start, count = map(register, (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
        transactions.append(("read", device, count))
        if not error:
            payload = current_input if device == 0x20 else bytes(9)
            cpu.mem_write(start, payload[:count])
        return_from_boundary(cpu, addr, size, data)

    def event(cpu, addr, size, data):
        events.append(register(UC_ARM_REG_R0))
        return_from_boundary(cpu, addr, size, data)

    def ready(result):
        def boundary(cpu, addr, size, data):
            cpu.reg_write(UC_ARM_REG_R0, result())
            return_from_boundary(cpu, addr, size, data)
        return boundary

    for address, handler in (
        (0xC62E, panel_write), (0xC638, panel_read), (0xC634, ready(lambda: 0)),
        (0xC5A8, ready(lambda: 0)), (0xC6A2, ready(lambda: error)),
        (0x7780, event), (0xC4D0, ready(lambda: 0)),
    ):
        cpu.hook_add(UC_HOOK_CODE, handler, begin=address, end=address)

    def poll(state=9):
        cpu.mem_write(PANEL, bytes((state,)))
        before = len(transactions)
        for _ in range(3):
            pipe.service(0xA1EC)
        return transactions[before:]

    def verify_read(count, device=0x20):
        start = 9 if device == 0x20 else 3
        assert poll(start) == [("select register", device, b"\0"), ("read", device, count)]
        assert read(cpu, PANEL + 0x28, 6) == setup_tail
        if device == 0x20 and not error:
            assert read(cpu, PANEL + 0x36, 6) == setup_tail

    def snapshot(sequence, length, status, payload):
        reply = probe(pipe, length)
        assert reply == pack("<IIBB14s", sequence, status, length, 0, payload), reply
        sample = decode(reply)
        assert sample["seq"] == sequence and sample["length"] == length
        if status == 0:
            assert sample["checksum_ok"] and bytes(sample["raw"]) == payload

    verify_read(8)
    assert len(events) >= 2
    assert probe(pipe, 14) == bytes(24)
    assert probe(pipe, 8) == bytes(24)  # An already queued request keeps its length.
    verify_read(9, device=0x10)
    assert read(cpu, PANEL_RAM + 24, 2) == b"\x0e\0"
    verify_read(14)
    verify_read(8)   # Autonomous fallback after the one-shot extended read.
    snapshot(1, 14, 0, current_input)
    verify_read(14)
    error = 4
    snapshot(2, 14, 0, current_input)
    verify_read(14)
    assert probe(pipe, 8) == pack("<IIBB14s", 3, 4, 14, 0, b"")
    error = 0
    verify_read(8)
    snapshot(4, 8, 0, STOCK_FRAME)
    # The live report's longer bytes must be zero padded for the next short read.
    assert read(cpu, PANEL_RAM + 18, 6) == bytes(6)
    cpu.mem_write(PANEL_RAM, b"\xff" * 28)
    entry = (DELTA + len(table_delta(original, compact_xor=True)) + 3) & ~3
    pipe.service(entry)
    assert read(cpu, PANEL_RAM, 4) == bytes(4)
    assert read(cpu, PANEL_RAM + 24, 4) == bytes(4)
    assert probe(pipe, 14) == bytes(24)
    verify_read(14)

    class ModeledUSB:
        def _vendor_in(self, code, value, index, length, operation):
            return pipe.transfer(request(0xC0, code, value, index, length))

    reader = Reader(ModeledUSB())
    reader.identify()
    sample = reader.sample(14)
    assert summarize([sample]) == {
        "samples": 1, "valid": 1, "i2c_errors": 0, "bad_checksum": 0,
        "left_contact": 1, "right_contact": 1,
        "extra_values_per_byte": [[value] for value in EXTRA],
    }
    assert reader.sample(14) is None
    current_input = bytes(4) + b"\xff" + bytes(3) + EXTRA
    verify_read(14)
    assert summarize([reader.sample(14)])["bad_checksum"] == 1
    print("EP0 enumeration, Controller gating, invalid requests, stock polling, 8/14-byte capture,")
    print("9-byte central XY isolation, extended-read failure, fallback, reset and Mac decoder passed.")


def test_installation(candidate):
    original = STOCK.read_bytes()[256:]
    app = candidate[256:]
    archive = STOCK.parent.parent / "incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip"
    with ZipFile(archive) as fixture:
        boot = fixture.read("mcu-boot.bin")
    assert sha256(boot).hexdigest() == BOOT_SHA
    for before, after in ((original, app), (app, original)):
        packets = [(START + offset, after[offset:offset + PACKET])
                   for offset in range(0, len(after), PACKET)]
        status, result, trace = replay(boot, before, packets)
        assert status == "complete" and result == after
        changed = {START + offset for offset in range(0, len(after), PAGE)
                   if before[offset:offset + PAGE] != after[offset:offset + PAGE]}
        assert {at for _, at, _ in trace} == changed
        assert IPL_PAGE not in changed
        assert replay(boot, after, packets) == ("complete", after, [])
        assert boot_choice(boot, after) == "application"
        assert boot_choice(boot, after, force_ipl=True) == "IPL"
        for action, address, _ in trace:
            state, partial, _ = replay(boot, before, packets, cut=(action, address))
            assert state == "cut"
            assert boot_choice(boot, partial) == ("application" if partial == after else "IPL")
    print(f"IPL install and restore matched their respective images with {len(changed)} changed pages;")
    print("all simulated erase/program interruption points repassed the native startup checks.")


if __name__ == "__main__":
    built = build(STOCK.read_bytes())
    if len(argv) > 1:
        assert Path(argv[1]).read_bytes() == built
    test(built)
    test_installation(built)
