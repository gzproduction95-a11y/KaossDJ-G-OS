"""Native linked panel handler, captured UART, and T4 input/clock paths."""
from struct import pack
from unittest.mock import patch

from check_beat import Desk, MODE, OFF, ON, TAP
from check_integrated import USB_START, USB_WAIT
from panel_side_controls import A_KEYS, B_KEYS
from test_six import session6, six
from unicorn import Uc
from validate import build6, m

if __package__:
    from .link import READY, boot_image
else:
    from link import READY, boot_image


class PanelDesk(Desk):
    def __init__(self, count):
        self.expected_stage = m.stage
        if count == 6:
            self.expected_stage = m.stage[:-276] + six(m.stock) + bytes(1)
        with patch.object(m, "session", session6 if count == 6 else m.session):
            super().__init__()
        assert m.read(self.c, READY, 4) == pack("<I", 1)

    def finish(self):
        with patch.object(m, "stage", self.expected_stage):
            return super().finish()


def midi(control, value):
    return bytes((0xb6, control, value))


def start(source, program, x=64, y=64):
    return midi(0x78, 1 + source) + midi(0x0c, x) + midi(0x0d, y) + midi(0x0e, program - 1)


def position(source, x, y):
    return midi(0x78, 0x21 + source) + midi(0x0c, x) + midi(0x0d, y)


def stop(source):
    return midi(0x78, 0x11 + source)


def wheels(d, left, right, *, slider_a=0, slider_b=0, right_keys=0):
    panel = bytes((slider_a, slider_b, left, right))
    keys = (right_keys >> 16).to_bytes(2, "big")
    d.c.mem_write(0x20001bbc, panel + bytes((sum(panel) & 255,)) + keys + bytes((sum(keys) & 255,)))
    d.run(0xa03c)
    d.run(0x76d0)


def mask(names, name):
    return 1 << names[name][0]


def verify_wheels(count):
    d = PanelDesk(count)
    wheels(d, 94, 0)
    assert d.wire == start(1, 52), d.wire.hex()
    d.clear()
    wheels(d, 148, 103)
    assert d.wire == position(1, 91, 64) + start(2, 75), d.wire.hex()
    d.clear()
    wheels(d, 254, 103)
    wheels(d, 1, 103)
    wheels(d, 254, 103)
    assert d.wire == position(1, 127, 64) + position(1, 126, 64), d.wire.hex()
    d.clear()
    d.event(0x22, 123)
    d.event(0x51, 4)
    assert position(1, 126, 123) in d.wire and position(2, 64, 4) in d.wire
    assert midi(0x78, 0x23) in d.wire
    d.clear()
    wheels(d, 0, 103)
    wheels(d, 0, 146)
    wheels(d, 0, 0)
    assert d.wire == stop(1) + position(2, 85, 4) + stop(2), d.wire.hex()
    d.clear()
    wheels(d, 0, 103)
    wheels(d, 148, 103)
    assert d.wire == start(2, 75, 64, 4) + start(1, 34, 64, 123), d.wire.hex()
    d.clear()
    d.touch(True)
    wheels(d, 148, 0)
    d.event(8, 98)
    d.event(9, 15)
    assert d.wire == stop(2), d.wire.hex()
    d.touch(False)
    assert d.wire == stop(2), d.wire.hex()
    d.clear()
    d.touch(True)
    assert d.wire == start(0, 1, 98, 15), d.wire.hex()
    d.touch(False)
    wheels(d, 0, 0)
    assert d.wire.endswith(stop(0) + stop(1))
    d.finish()


def assign(d, names, name, program):
    shift, key = mask(names, "Shift"), mask(names, name)
    d.program(program)
    d.keys(0)
    d.time(100)
    d.keys(shift)
    d.keys(shift | key)
    d.time(2500)
    d.keys(shift)
    d.keys(0)


def verify_transport(count):
    d = PanelDesk(count)
    d.keys(0)
    play = mask(A_KEYS, "Play")
    sync = mask(A_KEYS, "Sync")
    d.keys(play)
    d.keys(0)
    assert not d.wire
    assign(d, A_KEYS, "Play", 48)
    assert midi(0x78, 4) not in d.wire, d.wire.hex()
    assign(d, B_KEYS, "Cue", 42)
    d.clear()
    d.keys(play)
    assert d.wire == start(3, 48), d.wire.hex()
    d.clear()
    d.event(8, 12)
    d.event(9, 98)
    d.touch(True)
    d.keys(play | mask(B_KEYS, "Cue"))
    assert d.wire == position(3, 12, 64) + position(3, 12, 98), d.wire.hex()
    d.clear()
    d.keys(0)
    d.event(8, 23)
    assert d.wire == stop(3), d.wire.hex()
    d.touch(False)
    d.clear()
    d.touch(True)
    assert d.wire == midi(0x0c, 23) + midi(0x0d, 98) + ON, d.wire.hex()
    d.touch(False)
    d.clear()
    cue = mask(B_KEYS, "Cue")
    d.keys(cue)
    d.keys(0)
    assert d.wire == start(8, 42) + stop(8), d.wire.hex()
    d.clear()
    # A short Shift chord neither emits an effect nor stores a program.
    d.time(3000)
    shift = mask(A_KEYS, "Shift")
    d.keys(shift | sync)
    d.time(3399)
    d.keys(shift)
    d.keys(0)
    d.keys(sync)
    d.keys(0)
    assert not d.wire, d.wire.hex()
    # A Shift+wheel assignment captures the quarter at first contact.
    d.program(75)
    d.time(4000)
    d.keys(shift)
    wheels(d, 148, 0)
    wheels(d, 94, 0)
    d.time(6400)
    wheels(d, 0, 0)
    d.keys(0)
    assert not d.wire, d.wire.hex()
    wheels(d, 148, 0)
    assert d.wire == start(1, 75), d.wire.hex()
    d.finish()


def verify_all_keys(count):
    d = PanelDesk(count)
    for side, keys in enumerate((A_KEYS, B_KEYS)):
        for index, name in enumerate(("Play", "Sync", "Cue")):
            source = 3 + side * 3 + index
            key = mask(keys, name)
            d.clear()
            d.keys(key)
            d.keys(key)
            d.keys(0)
            assert not d.wire, d.wire.hex()
            assign(d, keys, name, 45 + source)
            assert not d.wire, d.wire.hex()
            d.keys(key)
            d.keys(key)
            d.keys(0)
            assert d.wire == start(source, 45 + source) + stop(source), d.wire.hex()
    d.finish()


def verify_existing_controls(count):
    def gestures(d):
        d.clear()
        d.keys(1 << 10)
        d.keys(0)
        d.keys(1 << 19)
        d.keys(0)
        wheels(d, 0, 0, slider_a=45, slider_b=75)
        wheels(d, 0, 0, slider_a=96, slider_b=122)
        wheels(d, 0, 0)
        d.finish()
        return bytes(d.wire)

    with_panel = gestures(PanelDesk(count))
    d = PanelDesk(count)
    d.c.mem_write(READY, bytes(4))
    native = gestures(d)
    assert with_panel and with_panel == native, (with_panel.hex(), native.hex())
    assert b"\xb7\x56" in native and b"\xb8\x56" in native
    assert b"\xb7\x66" in native and b"\xb8\x66" in native


def verify_input_fx_limit(count):
    d = PanelDesk(count)
    play = mask(A_KEYS, "Play")
    assign(d, A_KEYS, "Play", 86)
    assign(d, A_KEYS, "Play", 87)
    assign(d, A_KEYS, "Play", 120)
    d.program(86)
    d.clear()
    d.keys(play)
    d.keys(0)
    assert d.wire == start(3, 86) + stop(3), d.wire.hex()

    d.clear()
    wheels(d, 94, 103)
    assert d.wire == start(1, 52) + start(2, 75)
    d.clear()
    d.event(6, 1)
    assert d.wire.startswith(stop(1) + stop(2) + bytes.fromhex("c656")), d.wire.hex()
    assert m.read(d.c, 0x20000e71, 1) == b"\x56"
    wheels(d, 0, 0)
    d.clear()
    wheels(d, 94, 103)
    d.keys(play)
    d.keys(0)
    assert not d.wire
    d.touch(True)
    d.touch(False)
    assert d.wire == ON + OFF, d.wire.hex()
    d.program(120)
    d.clear()
    d.touch(True)
    d.touch(False)
    assert d.wire == ON + OFF, d.wire.hex()
    d.finish()


def verify_duplicate_wheels(count):
    d = PanelDesk(count)
    d.program(52)
    shift = mask(B_KEYS, "Shift")
    d.time(100)
    d.keys(shift)
    wheels(d, 0, 103, right_keys=shift)
    d.time(2500)
    wheels(d, 0, 0, right_keys=shift)
    d.keys(0)
    assert not d.wire

    wheels(d, 94, 0)
    wheels(d, 94, 103)
    wheels(d, 94, 146)
    wheels(d, 94, 0)
    wheels(d, 148, 0)
    wheels(d, 0, 0)
    assert d.wire == start(1, 52) + position(1, 91, 64) + stop(1), d.wire.hex()

    d.clear()
    wheels(d, 0, 103)
    wheels(d, 94, 103)
    wheels(d, 94, 146)
    wheels(d, 94, 0)
    # The declined left touch is still down and cannot re-arm itself.
    wheels(d, 148, 0)
    wheels(d, 0, 0)
    wheels(d, 94, 0)
    wheels(d, 0, 0)
    assert d.wire == (start(2, 52) + position(2, 85, 64) + stop(2) +
                      start(1, 52) + stop(1)), d.wire.hex()
    d.finish()


def verify_duplicate_center(count):
    d = PanelDesk(count)
    d.program(52)
    d.touch(True)
    wheels(d, 94, 0)
    d.event(8, 69)
    wheels(d, 148, 0)
    wheels(d, 0, 0)
    d.touch(False)
    assert d.wire == ON + midi(0x0c, 69) + OFF, d.wire.hex()

    d.clear()
    wheels(d, 94, 0)
    d.event(8, 71)
    d.touch(True)
    wheels(d, 148, 0)
    wheels(d, 0, 0)
    d.event(9, 29)
    d.touch(False)
    assert d.wire == start(1, 52) + position(1, 91, 64) + stop(1), d.wire.hex()
    d.clear()
    d.touch(True)
    d.touch(False)
    assert d.wire == midi(0x0c, 71) + midi(0x0d, 29) + ON + OFF, d.wire.hex()

    d.clear()
    d.touch(True)
    d.event(0x18, 127)
    d.event(0x18, 0)
    d.touch(False)
    d.clear()
    wheels(d, 94, 0)
    wheels(d, 0, 0)
    assert not d.wire
    d.event(0x18, 127)
    d.event(0x18, 0)
    d.clear()
    wheels(d, 94, 0)
    wheels(d, 0, 0)
    assert d.wire == start(1, 52) + stop(1), d.wire.hex()
    d.finish()


def verify_duplicate_transport(count):
    d = PanelDesk(count)
    play = mask(A_KEYS, "Play")
    assign(d, A_KEYS, "Play", 52)
    d.clear()
    wheels(d, 94, 0)
    d.keys(play)
    d.keys(0)
    wheels(d, 148, 0)
    wheels(d, 0, 0)
    assert d.wire == start(1, 52) + position(1, 91, 64) + stop(1), d.wire.hex()

    d.clear()
    d.touch(True)
    d.keys(play)
    d.event(8, 93)
    d.keys(0)
    d.touch(False)
    assert d.wire == ON + midi(0x0c, 93) + OFF, d.wire.hex()

    d.clear()
    d.keys(play)
    wheels(d, 94, 0)
    d.touch(True)
    d.event(9, 62)
    wheels(d, 0, 0)
    d.touch(False)
    d.keys(0)
    assert d.wire == start(3, 52) + position(3, 93, 62) + stop(3), d.wire.hex()
    d.finish()


def verify_duplicate_program_change(count):
    d = PanelDesk(count)
    d.program(74)
    d.touch(True)
    wheels(d, 0, 103)
    assert d.wire == ON + start(2, 75), d.wire.hex()
    d.clear()
    d.event(6, 1)
    assert d.wire.startswith(stop(2) + bytes.fromhex("c64a")) and OFF not in d.wire
    d.clear()
    wheels(d, 0, 146)
    wheels(d, 0, 0)
    wheels(d, 0, 103)
    wheels(d, 0, 0)
    d.event(8, 91)
    d.touch(False)
    assert d.wire == midi(0x0c, 91) + OFF, d.wire.hex()

    # A framed central voice continues using its trigger-time program
    # after the screen changes. A wheel on that old program still loses.
    d.program(52)
    d.clear()
    wheels(d, 0, 103)
    d.touch(True)
    assert d.wire == start(2, 75) + start(0, 52, 91, 64), d.wire.hex()
    d.event(6, 1)
    d.clear()
    wheels(d, 0, 0)
    wheels(d, 94, 0)
    wheels(d, 0, 0)
    d.event(9, 16)
    d.touch(False)
    assert d.wire == stop(2) + position(0, 91, 16) + stop(0), d.wire.hex()
    d.finish()


def verify_native(count):
    d = PanelDesk(count)
    d.program(52)
    d.event(8, 68)
    d.event(9, 97)
    d.touch(True)
    assert d.wire == midi(0x0c, 68) + midi(0x0d, 97) + ON, d.wire.hex()
    d.clear()
    wheels(d, 0, 103)
    assert d.wire == start(2, 75), d.wire.hex()
    d.event(8, 79)
    assert d.wire.endswith(midi(0x0c, 79))
    d.event(0x18, 127)
    d.event(0x18, 0)
    assert d.wire.endswith(midi(0x5f, 127))
    d.touch(False)
    assert d.wire.endswith(OFF)
    d.clear()
    wheels(d, 94, 103)
    assert not d.wire
    d.event(0x18, 127)
    d.event(0x18, 0)
    d.clear()
    wheels(d, 0, 103)
    wheels(d, 94, 103)
    assert d.wire == start(1, 52), d.wire.hex()
    wheels(d, 0, 0)
    d.program(67)
    d.sync()
    d.clear()
    d.touch(True)
    assert not d.wire
    wheels(d, 94, 0)
    assert d.wire == start(1, 52)
    d.clear()
    d.pulse(48)
    assert start(0, 67, 79, 97) in d.wire, d.wire.hex()
    d.touch(False)
    wheels(d, 0, 0)
    assert d.wire.endswith(stop(0) + stop(1)), d.wire.hex()
    d.program(52)
    d.touch(True)
    d.clear()
    d.keys(MODE)
    d.event(6, 1)
    d.keys(0)
    assert b"\xb6\x78\x7e\xc6\x4a" in d.wire and OFF not in d.wire
    d.touch(False)
    d.clear()
    d.time(6000)
    d.keys(TAP)
    d.keys(TAP | m.A)
    d.service(6040)
    assert midi(0x78, 0x52) in d.wire, d.wire.hex()
    d.keys(0)
    d.service(6100)
    assert midi(0x78, 0x56) in d.wire, d.wire.hex()
    d.finish()


def verify_missing_stage():
    d = PanelDesk(4)
    d.c.mem_write(READY, bytes(4))
    wheels(d, 94, 103)
    d.event(8, 12)
    d.touch(True)
    d.touch(False)
    assert d.wire == midi(0x0c, 12) + ON + OFF, d.wire.hex()
    d.finish()


def run(pair=None):
    if pair is None:
        from t5.storage import arm, spi

        vsb, target, stage, boot, entries = build6()
        vsb, overlay = boot_image(vsb, entries["panel_event"])
        vsb, combined = arm.link(vsb, stage, overlay)
        target = spi.extend(target, {}, arm_overlay=combined)
        pair = vsb, target, stage, boot, entries
    vsb, target, stage, boot, entries = pair
    with extended_boot_budget(), patch.object(m, "target", target, create=True), patch.multiple(
        m, vsb=vsb, stage=stage, boot=boot, entries=entries,
        create=True,
    ):
        for count in (4, 6):
            verify_wheels(count)
            verify_transport(count)
            verify_all_keys(count)
            verify_existing_controls(count)
            verify_input_fx_limit(count)
            verify_duplicate_wheels(count)
            verify_duplicate_center(count)
            verify_duplicate_transport(count)
            verify_duplicate_program_change(count)
            verify_native(count)
            print(f"PASS {count} channels, wheel reports, distinct FX, trigger order, Pitch Y, assignments, transport XY, HOLD, Looper and BTT.")
        verify_missing_stage()


def extended_boot_budget():
    """Keep the inherited startup path while allowing the larger SPI CRC."""
    original = Uc.emu_start

    def emulate(cpu, begin, end, timeout=0, count=0):
        if begin == (USB_START | 1) and end == USB_WAIT and count == 300_000:
            count = 500_000
        return original(cpu, begin, end, timeout=timeout, count=count)

    return patch.object(Uc, "emu_start", emulate)


if __name__ == "__main__":
    run()
