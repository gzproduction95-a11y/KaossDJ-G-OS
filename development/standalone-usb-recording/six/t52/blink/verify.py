"""Run real ARM display, panel and UART code without a device."""
from dataclasses import replace
from pathlib import Path
from sys import argv
from types import SimpleNamespace
from unittest.mock import patch as mock
from unicorn import UC_HOOK_CODE

import candidate51
from check_ep0 import ControlPipe
from check_recording import return_from_boundary
from tempo.verify_tempo import SCREEN, STATE, pulse_train
from t5.panel import check_panel as panel
from t5.storage.regression import inherited

from . import BASE, panel_source, patch


def leds(desk):
    bank = desk.c.mem_read(STATE + 16, 1)[0]
    assert bank in (0, 1), bank
    start = SCREEN - 4 * bank
    return tuple(bytes(desk.c.mem_read(start + i * 8 + 1, 3)) for i in range(5))


def verify_assignments(candidate):
    blank = (bytes(3),) * 5
    expected_spans = [[False, 125], [True, 125]] * 2 + [[False, 125], [True, 200]]
    with inherited(candidate):
        for count in (4, 6):
            desk = panel.PanelDesk(count)
            confirmed = []
            desk.c.hook_add(UC_HOOK_CODE, lambda *args: confirmed.append(1), begin=BASE, end=BASE)
            # The timer loop also services three unrelated synthetic peripheral
            # tasks. Leave the native scheduler, display and panel paths live.
            for address in (0xbef0, 0xbff0, 0x7b20):
                desk.c.hook_add(UC_HOOK_CODE, return_from_boundary, begin=address, end=address)

            def poll(ticks):
                desk.time(ticks)
                ControlPipe.service(desk.p, 0xc042, instruction_limit=400000)

            def start(program, kind, side):
                keys = (panel.A_KEYS, panel.B_KEYS)[side]
                shift = panel.mask(keys, "Shift")
                key = panel.mask(keys, "Play")
                angles = (0, 103) if side else (94, 0)
                desk.program(program)
                desk.run(0xa566)
                native = leds(desk)
                # Exercise the panel's 32-bit elapsed calculation and the
                # periodic scheduler's 24-bit counter through wrap.
                t = 0xfffffc00
                desk.c.mem_write(0x20002ae8, bytes(4))
                poll(t)
                desk.keys(shift)
                if kind == "transport":
                    desk.keys(shift | key)
                else:
                    panel.wheels(desk, *angles, right_keys=shift if side else 0)
                return t, native

            def release(kind, side, shift_first):
                keys = (panel.A_KEYS, panel.B_KEYS)[side]
                shift = panel.mask(keys, "Shift")
                key = panel.mask(keys, "Play")
                if shift_first:
                    desk.keys(key if kind == "transport" else 0)
                elif kind == "transport":
                    desk.keys(shift)
                else:
                    panel.wheels(desk, 0, 0, right_keys=shift if side else 0)

            def end(kind, side):
                if kind == "jog":
                    panel.wheels(desk, 0, 0)
                desk.keys(0)

            def trigger(kind, side, program):
                desk.clear()
                if kind == "transport":
                    mask = panel.mask((panel.A_KEYS, panel.B_KEYS)[side], "Play")
                    desk.keys(mask)
                    desk.keys(0)
                else:
                    panel.wheels(desk, *((0, 103) if side else (94, 0)))
                    panel.wheels(desk, 0, 0)
                assert panel.midi(0x0e, program - 1) in desk.wire, (kind, side, desk.wire.hex())

            for kind in ("transport", "jog"):
                for side in (0, 1):
                    p = 79 + side if kind == "transport" else 58 + side
                    before = len(confirmed)
                    t, native = start(p, kind, side)
                    poll(t + 2396)
                    assert len(confirmed) == before and leds(desk) == native, (
                        kind, side, len(confirmed), before, leds(desk), native,
                        bytes(desk.c.mem_read(STATE, 24)).hex(),
                    )
                    desk.clear()
                    poll(t + 2400)
                    assert len(confirmed) == before + 1, (kind, side, confirmed)
                    assert native != blank and leds(desk) == blank and not desk.wire
                    spans = []
                    for tick in range(825):
                        lit = leds(desk) == native
                        assert lit or leds(desk) == blank, (count, kind, side, tick)
                        if not spans or spans[-1][0] != lit:
                            spans.append([lit, 0])
                        spans[-1][1] += 1
                        if tick < 824:
                            poll(t + 2400 + (tick + 1) * 4)
                    assert spans == expected_spans, (kind, side, spans)
                    assert len(confirmed) == before + 1 and not desk.wire
                    release(kind, side, shift_first=False)
                    assert bytes(desk.c.mem_read(STATE, 1)) == bytes(1)
                    assert leds(desk) == native and not desk.wire
                    end(kind, side)
                    trigger(kind, side, p)

                    # Release Shift first shortly into the blank phase. The
                    # confirmation stops immediately and the new setting survives.
                    p -= 2
                    t, native = start(p, kind, side)
                    poll(t + 2400)
                    assert len(confirmed) == before + 2 and leds(desk) == blank
                    release(kind, side, shift_first=True)
                    assert leds(desk) == native and bytes(desk.c.mem_read(STATE, 1)) == bytes(1)
                    end(kind, side)
                    trigger(kind, side, p)

            before = len(confirmed)
            for kind in ("transport", "jog"):
                for side in (0, 1):
                    for p, shift_first in ((52, False), (52, True), (87, False), (120, True)):
                        t, native = start(p, kind, side)
                        if p == 52:
                            poll(t + 2396)
                            desk.time(t + 2399)
                            release(kind, side, shift_first)
                            poll(t + 2400)
                        else:
                            poll(t + 2400)
                            release(kind, side, shift_first)
                        end(kind, side)
                        assert len(confirmed) == before, (kind, side, p, shift_first)
                        assert leds(desk) == native and bytes(desk.c.mem_read(STATE + 4, 4)) == bytes(4)
            desk.finish()
            print(f"PASS {count} outs: native timer while held, threshold wrap, exactly three flashes, both release orders, invalid and early holds")


def ordinary_display(candidate, controller=False):
    with inherited(candidate):
        if controller:
            m = panel.m
            pipe = m.prepare_capture(m.stock, candidate.vsb[256:], controller=True,
                                     initialize=True, boot=candidate.ipl)
            session = SimpleNamespace(cpu=pipe.cpu, pipe=pipe)
            cpu = pipe.cpu
            assert cpu.mem_read(0x20000e70, 1) == bytes([1])
            assert cpu.mem_read(panel.READY, 4) == bytes(4)

            def keys(mask):
                m.buttons(session, mask)
                pipe.service(0x76d0)
        else:
            desk = panel.PanelDesk(4)
            pipe, cpu, keys = desk.p, desk.c, desk.keys

        snapshots = []
        confirmations = []
        cpu.hook_add(UC_HOOK_CODE, lambda *args: confirmations.append(1), begin=BASE, end=BASE)
        # Record native effect selection and both display refresh paths.
        for preset in (1, 52, 79, 120):
            cpu.mem_write(0x20000e71, bytes([preset - 1]))
            pipe.service(0x601c)
            snapshots.append(bytes(cpu.mem_read(SCREEN - 4, 40)))
        cpu.reg_write(panel.m.UC_ARM_REG_R0, (1 << 24) | (6 << 8))
        pipe.service(0x7780)
        pipe.service(0x76d0)
        snapshots.append(bytes(cpu.mem_read(SCREEN - 4, 40)))
        if controller:
            for side in (panel.A_KEYS, panel.B_KEYS):
                shift, play = (panel.mask(side, key) for key in ("Shift", "Play"))
                cpu.mem_write(0x20000e71, bytes([78]))
                cpu.mem_write(0x20004364, (100).to_bytes(4, "little"))
                keys(shift)
                keys(shift | play)
                cpu.mem_write(0x20004364, (2500).to_bytes(4, "little"))
                keys(shift)
                keys(0)
                snapshots.append(bytes(cpu.mem_read(SCREEN - 4, 40)))
        assert not confirmations, (controller, confirmations)
        return snapshots


if __name__ == "__main__":
    from compact52 import compact, seeded

    source = candidate51.panel_source
    with (mock.object(candidate51, "panel_source", lambda: compact(panel_source(source()))),
          candidate51.isolated(), seeded()):
        _, value = candidate51.candidate()
    value = replace(value, vsb=patch(value.vsb))
    if len(argv) == 3:
        value = replace(value, vsb=Path(argv[1]).read_bytes(), dsp=Path(argv[2]).read_bytes())
    verify_assignments(value)
    if len(argv) == 1:
        pulse_train(next(candidate51.T5.glob("*.vsb")).read_bytes(), value.vsb)
    release = candidate51.T5.with_name("DualDeck-T5.1")
    old = replace(value, vsb=next(release.glob("*.vsb")).read_bytes(), dsp=next(release.glob("*.bin")).read_bytes())
    for controller in (False, True):
        assert ordinary_display(old, controller) == ordinary_display(value, controller)
    print("PASS T5.1 display parity for ordinary presets and Controller long Shift gestures")
