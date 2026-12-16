"""Execute the patched DSP UART parser and native deferred queue in GNU sim."""
from struct import iter_unpack

from check_dsp_trace_layout import loaded_ranges
from extract_dsp_region import extract_region
from run_live import uart
from side import asm
from t5.storage.spi import T4_BIN, extend
from verify_fx import C, config, d, engine, fx, load, model, run

from .controller import MODE, STATE, SHADOW_LOAD, SHADOW_STOP, SHADOW_XY, patch

QUEUE = 0xe94130
OBSERVE = 0xcc9200
ALLOCATIONS = OBSERVE + 20
FULL = OBSERVE + 24


def fixture(*, real=False, queued=False):
    # The scheduler alone is simulated. Real UART decode, native queue
    # marshal, background dispatch, primary load and buttons still run.
    if real:
        from loader import build

        linked = build()
        graph_input, additions = linked.work, linked.blocks
    else:
        graph_input = bytearray(T4_BIN)
        additions = patch(graph_input)
    data = extend(bytes(graph_input), additions)
    graph = {a: bytearray(extract_region(data, 2, a, len(blob)))
             for a, blob in engine.fixture.sections.items()}
    for a, z in loaded_ranges(data)[1]:
        if 0xe78000 <= a < 0xe80000:
            graph[a] = bytearray(extract_region(data, 2, a, z - a))
    for address, content in additions.items():
        graph[address] = bytearray(content)
    graph[OBSERVE] = bytearray(28)
    stubs = (
        (SHADOW_LOAD, f'''{load("P0", OBSERVE)}
[P0]=R0; [P0+4]=R1; [P0+8]=R2;
R3=[P0+12]; R3+=1; [P0+12]=R3;
R0=1; RTS;'''),
        (SHADOW_XY, f'''{load("P0", OBSERVE)}
[P0+4]=R0; [P0+8]=R1; RTS;'''),
        (SHADOW_STOP, f'''{load("P0", OBSERVE)}
R3=[P0+16]; R3+=1; [P0+16]=R3; RTS;'''),
    )
    for address, source in (() if real else stubs):
        code = asm('.text\n' + source + '\n')
        if len(code) > 16 and address != SHADOW_STOP:
            veneer = address + 0xc0
            graph[veneer] = code
            code = asm('.text\n' + load('P1', veneer) + '\nJUMP(P1);\n')
        graph[address] = bytearray(code)
    put = d.prepare_graph(graph, 48000)
    model(put)
    for address in (0xffa0ae46, 0xffa07eac, 0xffa0806a, 0xffa07d70, 0xffa0aee4):
        put(address, C.halfwords(0x6000, 0x0010))
    if queued:
        allocator = 0xcc9300
        graph[allocator] = asm(f""".text
{load('P0', FULL)}
R0=[P0]; CC=R0==0; IF !CC JUMP rejected;
R0=[P0-4]; R1=R0; R1+=1; [P0-4]=R1;
rejected:
RTS;
""")
        put(0xffa0ae46, asm('.text\n' + load('P1', allocator) + '\nJUMP(P1);\n'))
        # Suppress stock log transport when simulating an exhausted pool.
        put(0xe9f2b8, C.halfwords(0x0010))
    put(0xff803db0, b"\x01\0\0\0")
    return graph


def send(control, value):
    return uart(0xb6 | (control << 8) | (value << 16))


def pump(slot=0):
    return C.call(0xffa0af9a, QUEUE + 32 * slot)


def start(source, program, x=64, y=64):
    return send(0x78, 1 + source) + send(0xc, x) + send(0xd, y) + send(0xe, program - 1)


def xy(source, x, y):
    return send(0x78, 0x21 + source) + send(0xc, x) + send(0xd, y)


def stop(source):
    return send(0x78, 0x11 + source) + pump()


def snapshot():
    return C.readout(((MODE, 4), (STATE, 16), (OBSERVE, 20),
                      (0xe79100, 16), (QUEUE + 4, 4), (QUEUE + 0x18, 4)))


def parse(raw):
    assert len(raw) % 64 == 0, len(raw)
    for row in iter_unpack('<16I', raw):
        rx, native, active, program = (v.to_bytes(4, 'little') for v in row[1:5])
        yield dict(mode=row[0], active=tuple(active[:2]), pending=rx,
                   native=tuple(native), selected=program[0], shadow=row[5:10],
                   legacy=row[10:14], tag=row[14] & 255, event=row[15])


def test():
    code = config()
    # Two wheels before their worker, then both orders of source release.
    code += start(1, 52, 64, 71) + snapshot() + pump() + snapshot()
    code += start(2, 75, 64, 21) + pump() + snapshot()
    code += xy(1, 42, 11) + pump() + snapshot()
    code += xy(2, 65, 89) + pump() + snapshot()
    code += start(6, 42) + pump() + snapshot()
    code += stop(1) + snapshot() + stop(2) + snapshot()
    # Invalid field never publishes, new header can re-arm immediately.
    code += fx.absolute_write(QUEUE + 4, 0x7d) + send(0x78, 3) + send(0xe, 0) + snapshot()
    code += start(2, 75) + pump() + snapshot()
    code += start(0, 52, 20, 44) + pump() + snapshot()
    code += stop(0) + snapshot() + stop(2) + snapshot()
    # A native gate and HOLD consume one position without stealing XY.
    code += send(0xc, 106) + pump() + send(0xd, 116) + pump()
    code += send(0x5c, 127) + pump() + send(0x5f, 127) + pump()
    code += start(1, 34, 22, 43) + pump() + snapshot()
    code += send(0x5c, 0) + pump() + snapshot()
    code += send(0x5f, 0) + pump() + snapshot()
    # Legacy arm is denied while a dynamic effect is active.
    code += send(0x78, 0x7e) + snapshot() + stop(1) + snapshot()
    code += send(0x78, 0x7e) + snapshot()
    # State of a genuinely active frozen T4 pair blocks another effect.
    code += fx.absolute_write(0xe79104, 1) + start(2, 75) + pump() + snapshot()
    code += C.halfwords(0x6000, C.HALT)
    states = list(parse(run(fixture(), code)))
    modes = [0, 3, 6, 6, 6, 6, 0, 0, 0, 3, 6, 3, 0, 2, 2, 3, 3, 0, 0, 0]
    assert [row["mode"] for row in states] == modes, states
    assert states[0]["active"] == (0, 0) and states[0]["tag"] == 0x4f
    assert states[0]["event"] == 0, states[0]
    assert states[1]["active"] == (0, 2) and states[1]["shadow"][:4] == (51, 64, 71, 1)
    assert states[2]["active"] == (3, 2) and states[2]["selected"] == 74
    assert states[3]["shadow"][:4] == (51, 42, 11, 1)
    assert states[4]["shadow"] == states[3]["shadow"]
    assert states[5]["active"] == states[4]["active"]
    assert states[6]["active"] == (3, 0) and states[6]["shadow"][4] == 1
    assert states[7]["active"] == (0, 0)
    assert states[8]["tag"] == 0x7d and states[8]["pending"][1] == 0
    assert states[10]["active"] == (1, 3)
    assert states[11]["active"] == (0, 3)
    assert states[12]["active"] == (0, 0)
    assert [row["native"][0] for row in states[13:16]] == [7, 6, 0]
    assert states[16]["legacy"][0] == 0 and states[18]["legacy"][0] == 1
    assert states[19]["active"] == (0, 0)
    print("PASS real UART, native queue marshalling and foreground dispatch. Shadow callbacks recorded by fixture.")
    print("PASS two-source order/ownership, native HOLD, reserved bytes, malformed frames, legacy exclusion and restore.")


def test_real_load():
    from loader import SLOTS

    graph = fixture(real=True)
    code = config()
    code += start(1, 79, 91, 120) + pump() + snapshot()
    # Preset 79 has live history in the native fifth bank alias. Neither
    # a native program borrow nor its deferred restore may clear that bank.
    code += fx.absolute_write(SLOTS[3], 0x4c52123e)
    code += start(2, 52, 64, 72) + pump() + snapshot()
    code += xy(1, 27, 81) + pump()
    code += xy(2, 52, 119) + pump() + snapshot()
    # An ordinary C6 while in a temporary preset is reserved for restore.
    code += uart(0xc6 | (33 << 8)) + pump() + C.call(0xb05ebe, 0x88400) + snapshot()
    code += stop(2) + snapshot() + stop(1) + snapshot()
    code += C.readout(((SLOTS[3], 4),))
    code += C.halfwords(0x6000, C.HALT)
    out = run(graph, code)
    assert out[-4:] == bytes.fromhex("3e12524c"), out[-4:].hex()
    states = list(parse(out[:-4]))
    assert [r["mode"] for r in states] == [3, 6, 6, 6, 3, 0], states
    assert [r["active"] for r in states] == [(0, 2), (3, 2), (3, 2), (3, 2), (0, 2), (0, 0)], states
    assert [r["legacy"][2] for r in states[1:5]] == [52, 52, 52, 34], states
    print("PASS real shadow 79 and temporary primary 52, live XY, C6 isolation and restore to 34, shared bank retained.")


def test_burst():
    # Interleaved controls collapse to a single wake event. A superseded
    # partial START publishes no work. Simulate a failed STOP allocation,
    # then enter the foreground through an unrelated already-queued job.
    code = config()
    code += start(1, 52) + send(0x78, 3) + send(0xc, 25)
    code += start(2, 75)
    for index in range(64):
        code += xy(1, 21, index) + xy(2, 15, index)
    code += xy(1, 21, 39) + xy(2, 15, 113)
    code += snapshot() + C.readout(((ALLOCATIONS, 4),))
    code += pump() + snapshot()
    code += fx.absolute_write(FULL, 0xffffffff)
    code += send(0x78, 0x12) + xy(1, 87, 95) + snapshot()
    code += fx.absolute_write(QUEUE + 4, 0x40) + pump() + snapshot()
    code += send(0x78, 0x13) + snapshot()
    code += fx.absolute_write(QUEUE + 4, 0x41) + pump() + snapshot()
    code += fx.absolute_write(FULL, 0)
    # A new contact on the same source after STOP has a new generation.
    code += start(2, 75) + pump(1) + snapshot()
    code += send(0x78, 0x13) + start(2, 34, 71, 98) + pump(2) + snapshot()
    code += C.halfwords(0x6000, C.HALT)
    raw = run(fixture(queued=True), code)
    assert raw[64:68] == bytes((1, 0, 0, 0)), raw[64:68].hex()
    states = list(parse(raw[:64] + raw[68:]))
    assert [row["mode"] for row in states] == [0, 6, 6, 0, 0, 0, 3, 3], states
    assert states[0]["active"] == (0, 0)
    assert states[1]["shadow"][:4] == (51, 21, 39, 1)
    assert states[3]["active"] == (3, 0)
    assert states[5]["active"] == (0, 0)
    assert states[6]["shadow"][:4] == (74, 64, 64, 2)
    assert states[7]["shadow"][:4] == (33, 71, 98, 3)
    print("PASS one wake for 130 interleaved XY frames, two lost-allocation STOPs recovered after ordinary jobs, same-source reentry.")


def test_fx_boundary():
    graph = fixture(real=True)
    code = config()
    code += start(1, 87) + pump() + snapshot()
    code += start(1, 86) + pump() + snapshot()
    code += start(2, 120) + pump() + snapshot()
    code += uart(0xc6 | (86 << 8)) + pump() + C.call(0xb05ebe, 0x88400) + snapshot()
    code += start(1, 52) + pump() + snapshot()
    code += send(0x5c, 127) + pump() + snapshot()
    code += send(0x5c, 0) + pump() + snapshot()
    code += uart(0xc6 | (119 << 8)) + pump() + C.call(0xb05ebe, 0x88400) + snapshot()
    code += C.halfwords(0x6000, C.HALT)
    states = list(parse(run(graph, code)))
    assert [r["mode"] for r in states] == [0, 3, 3, 0, 0, 0, 0, 0], states
    assert [r["active"] for r in states] == [(0, 0), (0, 2), (0, 2)] + [(0, 0)] * 5
    assert states[3]["legacy"][2] == 87
    assert [r["native"][0] for r in states[5:7]] == [5, 0]
    assert states[7]["legacy"][2] == 120
    print("PASS FX 86 admitted; 87 and 120 rejected by dynamic protocol; native tone 87 ends dynamic chain and keeps touch/release.")


def test_borrowed_looper_prime():
    from rolling import HEAD, RING

    graph = fixture(real=True)
    for program in (66, 77, 80, 83):
        code = config()
        code += fx.absolute_write(HEAD, 1) + fx.absolute_write(HEAD + 4, 1)
        code += fx.absolute_write(RING, 0x1273874d)
        code += start(1, 52) + pump() + start(2, program) + pump() + snapshot()
        base = 0xff900d9c if program == 66 else 0xff900dc4
        offsets = "" if program == 66 else "P2=P1+P2; P1+=-2; P2+=-2;"
        code += asm(f""".text
{load('P0', base)}
P1=[P0];
{load('P2', 384000)}
P0=P1;
P1=P1+P2;
{offsets if offsets else "P2=P0;"}
R0=W[P1] (Z); OUTC R0; R0>>=8; OUTC R0;
R0=W[P2] (Z); OUTC R0; R0>>=8; OUTC R0;
""")
        code += C.halfwords(0x6000, C.HALT)
        out = run(graph, code)
        assert out[-4:] == bytes.fromhex("4d877312"), (program, out.hex())
        state, = parse(out[:-4])
        assert state["mode"] == 6 and state["active"] == (3, 2)
    print("PASS actual rolling input copied into borrowed primary history before first touch, programs 66/77/80/83.")


if __name__ == "__main__":
    test()
    test_real_load()
    test_burst()
    test_fx_boundary()
    test_borrowed_looper_prime()
