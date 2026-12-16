"""Exercise side controls through the stock 1.06 Standalone report decoder."""

from hashlib import sha256

from envlab import ROOT
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1

from check_master import CONTROL_ACTIVE, MODE
from check_recording import VSB_SHA, call, fixture, read, return_from_boundary


A_KEYS = {"Cue": (0, 0x42), "Shift": (1, 0x3F), "Mode": (2, 0x4E),
          "Play": (5, 0x40), "Sync": (9, 0x41)}
B_KEYS = {"Sync": (18, 0x70), "Cue": (22, 0x71), "Shift": (26, 0x6E),
          "Mode": (27, 0x7D), "Play": (30, 0x6F)}

# Redirect two Play keys to FX and the two wheel contact/position pairs to
# the existing filter controls. This is a simulator hook at event enqueue.
PLAY_TO_FX = {0x40: 0x3D, 0x6F: 0x6C}
WHEEL_TOUCH_TO_SLIDER = {0x27: 0x2D, 0x56: 0x5C}
WHEEL_POS_TO_SLIDER = {0x28: 0x2E, 0x57: 0x5D}


def panel(stock, remap=False):
    cpu = fixture(stock, None)
    call(cpu, 0x77B8)
    assert read(cpu, MODE, 1) == b"\0"
    cpu.mem_write(CONTROL_ACTIVE, b"\1")
    events, commands = [], []

    def observe_event(machine, *_):
        event = machine.reg_read(UC_ARM_REG_R0)
        control, value = (event >> 8) & 0xFF, event >> 24
        events.append((control, value))
        if not remap:
            return
        if control in PLAY_TO_FX:
            target = PLAY_TO_FX[control]
        elif control in WHEEL_TOUCH_TO_SLIDER:
            target = WHEEL_TOUCH_TO_SLIDER[control]
            value = 254 if value else 0
        elif control in WHEEL_POS_TO_SLIDER:
            target = WHEEL_POS_TO_SLIDER[control]
            value = 254 - value
        else:
            return
        machine.reg_write(UC_ARM_REG_R0, (event & 0x00FF00FF) | (target << 8) | (value << 24))

    def observe_command(machine, *args):
        address = machine.reg_read(UC_ARM_REG_R0)
        length = machine.reg_read(UC_ARM_REG_R1)
        commands.append(read(machine, address, length))
        return_from_boundary(machine, *args)

    for address, hook in ((0x7780, observe_event), (0xC7A2, observe_command),
                          (0xB50C, return_from_boundary)):
        cpu.hook_add(UC_HOOK_CODE, hook, begin=address, end=address)

    def submit(keys=0, wheels=(0, 0), sliders=(0, 0), corrupt_wheels=False):
        events.clear()
        commands.clear()
        a_keys = (keys & 0xFFFF).to_bytes(2, "big")
        b_keys = (keys >> 16).to_bytes(2, "big")
        touch = bytes((*sliders, *wheels))
        touch_sum = ((sum(touch) & 0xFF) + corrupt_wheels) & 0xFF
        cpu.mem_write(0x20001BBC, touch + bytes([touch_sum]) + b_keys + bytes([sum(b_keys) & 0xFF]))
        cpu.mem_write(0x20001BD8, bytes(6) + a_keys + bytes([sum(a_keys) & 0xFF]))
        call(cpu, 0xA03C)
        call(cpu, 0xA120)
        call(cpu, 0x76D0)
        assert read(cpu, MODE, 1) == b"\0"
        return tuple(events), tuple(commands)

    return submit


def check_stock(stock):
    submit = panel(stock)
    for bit, control in (*A_KEYS.values(), *B_KEYS.values()):
        assert stock[0xFC9A - 0x5000 + bit] == control
        held = 1 << bit
        assert submit(keys=held) == (((control, 127),), ())
        assert submit(keys=held) == ((), ())
        assert submit() == (((control, 0),), ())
    both_play = (1 << A_KEYS["Play"][0]) | (1 << B_KEYS["Play"][0])
    assert submit(keys=both_play) == (((0x6F, 127), (0x40, 127)), ())
    assert submit() == (((0x6F, 0), (0x40, 0)), ())

    for deck, touch, position in ((0, 0x27, 0x28), (1, 0x56, 0x57)):
        for report, expected in ((1, ((touch, 127),)), (30, ((position, 29),)),
                                 (50, ((position, 49),)), (50, ()),
                                 (110, ((position, 109),)), (0, ((touch, 0),))):
            wheels = (report, 0) if deck == 0 else (0, report)
            assert submit(wheels=wheels) == (expected, ())
    assert submit(wheels=(31, 99), corrupt_wheels=True) == ((), ())
    assert submit(wheels=(31, 99)) == (((0x28, 30), (0x27, 127), (0x57, 98), (0x56, 127)), ())
    assert submit() == (((0x27, 0), (0x56, 0)), ())
    print("Stock: 10 buttons, both wheels, simultaneous input and invalid touch checksum passed.")


def check_remap(stock):
    submit = panel(stock, remap=True)
    for keys, status in ((A_KEYS, 0xB7), (B_KEYS, 0xB8)):
        bit, control = keys["Play"]
        for enabled in (127, 0):
            assert submit(keys=1 << bit) == (((control, 127),), (bytes([status, 0x57, enabled]),))
            assert submit(keys=1 << bit) == ((), ())
            assert submit() == (((control, 0),), ())
    print("Remap: each Play key toggled its own native FX twice. Hold and release sent no repeat.")

    # Compare the entire sequence of commands with an equivalent factory slider gesture.
    stock_slider = panel(stock)
    for deck, status in ((0, 0xB7), (1, 0xB8)):
        sent = []
        for report in (30, 50, 110, 50, 0):
            position = (report, 0) if deck == 0 else (0, report)
            _, commands = submit(wheels=position)
            _, reference = stock_slider(sliders=position)
            assert commands == reference, (deck, report, commands, reference)
            sent.extend(commands)
        assert sent and all(packet[:2] == bytes([status, 0x66]) for packet in sent)
        assert len(set(sent)) >= 3
    print("Remap: each wheel reproduced the factory filter commands for its own deck.")


if __name__ == "__main__":
    image = (ROOT / "official" / "KaossDJ_v0106.vsb").read_bytes()
    assert sha256(image).hexdigest() == VSB_SHA
    check_stock(image[256:])
    check_remap(image[256:])
