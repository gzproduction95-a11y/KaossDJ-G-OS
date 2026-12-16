"""Compose fixtures for the original KAOSS DJ Blackfin effects engine."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
import random
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
import wave

LAB = Path(__file__).resolve().parent
sys.path.insert(0, str(LAB.parent))

from check_dub_echo import Fixture, WORK
from read_fx import COUNT, FIRST, INDEX, MODULES, SIZE, STRIDE, dsp, extract_region
from render_dub_echo import absolute_write, assemble, branch_to_fixture, drum_loop, write_wav

SAMPLE_CODE = 0x53000
MODULE_TABLE = 0x54000
CUSTOM = 45
MUTE = 1
CALLBACKS = 0xFF80083C
SLOT_PARAMS = 0xFF8011A4
PCM_LIMIT = (1 << 31) - 1
PRESET_RECORD = 0xAED75E
CONTROL_FIRST = 0x5E
CONTROL_SIZE = 28
SUPPORTED_STOCK = (MUTE, 9, 23, 35)


@dataclass(frozen=True)
class Slot:
    module: int
    donor: tuple = ()
    inputs: tuple = ((0, 127),)
    send: int = 127


@dataclass(frozen=True)
class Axis:
    axis: str
    slot: int
    param: int
    start: int
    end: int


@dataclass(frozen=True)
class Result:
    pcm: bytes
    slots: bytes
    peak_cycles: int


@dataclass(frozen=True)
class Resident:
    image: bytes
    table: int
    routine: int
    size: int


def bounded(value, minimum, maximum, field):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{field}: expected an integer in {minimum}–{maximum}, got {value!r}")
    return value


def module_data(table, base, routine):
    """Extend a verified 45-entry table with a descriptor and one parameter."""
    if len(table) != CUSTOM * 4 or base % 4 or routine % 4:
        raise ValueError("Incompatible module table or unaligned load address.")
    desc, param_table, param, name = 184, 236, 240, 260
    module_label, parameter_label = b"GZ Bit Depth\0", b"Bits\0"
    parameter_name = name + len(module_label)
    output = bytearray(table + bytes(280 - len(table)))
    struct.pack_into("<I", output, CUSTOM * 4, base + desc)
    struct.pack_into("<13I", output, desc, base + name, 0x01000001, 0, 0, 0, base + param_table,
                     routine, 0, routine + 0x60, 0, 0, 0, 0)
    struct.pack_into("<I", output, param_table, base + param)
    struct.pack_into("<I4HII", output, param, base + parameter_name, 24 * 256, 0, 127, 127, routine + 0x80, 0)
    output[name:parameter_name] = module_label
    output[parameter_name:parameter_name + len(parameter_label)] = parameter_label
    return bytes(output)


class Engine:
    def __init__(self, sim, assembler, objcopy):
        self.fixture = Fixture(sim)
        self.sim = Path(sim)
        self.stock = dsp.DUMP.read_bytes()
        with TemporaryDirectory(prefix="kdj-fx-lab-tools-") as tmp:
            self.runner, self.dma, self.bit_depth = (
                assemble(source, assembler, objcopy, Path(tmp))
                for source in (LAB / "graph_test.S", LAB.parent / "dub_echo_mdma.S", LAB / "bit_depth.S"))
        self.descriptors = self.region(MODULES, 45 * 4)
        assert struct.unpack_from("<I", self.descriptors, 0)[0] == struct.unpack_from(
            "<I", self.descriptors, 44 * 4)[0]

    @lru_cache(maxsize=512)
    def region(self, address, size):
        return extract_region(self.stock, 2, address, size)

    def preset(self, number):
        bounded(number, 1, COUNT, "program number")
        address, = struct.unpack("<I", self.region(INDEX + (number - 1) * 4, 4))
        return self.region(address, SIZE)

    def descriptor(self, module):
        address, = struct.unpack_from("<I", self.descriptors, module * 4)
        return self.region(address, 52)

    def resources(self, preset):
        """Mirror the stock allocation limits that this fixture can identify."""
        relocated, writes, reads = 0, 0, 0
        for index in range(5):
            module = preset[FIRST + index * STRIDE]
            if module == CUSTOM:
                continue  # Here it executes directly from its loaded address.
            if module not in SUPPORTED_STOCK:
                raise ValueError(f"Module {module} has not been qualified for this fixture.")
            desc = self.descriptor(module)
            words = struct.unpack("<13I", desc)
            writes += desc[5]
            reads += desc[6]
            if desc[10] == 1:
                relocated += words[7] - words[6]
            elif words[3]:
                count, start = struct.unpack("<II", self.region(words[3], 8))
                for slot, begin, end in struct.iter_unpack("<III", self.region(start, count * 12)):
                    relocated += end - begin
        if not 0 <= relocated < 0x2710:
            raise ValueError(f"The stock effect-code window would overflow with {relocated} bytes.")
        if not (0 <= writes < 77 and 0 <= reads < 77):
            raise ValueError(f"DMA descriptor space exceeded ({writes} writes, {reads} reads).")
        return {"factory_relocated_bytes": relocated, "dma_write_entries": writes, "dma_read_entries": reads}

    def compile(self, name, slots, axes):
        """Build one simulated preset. Input 0 is dry and 1–5 are slot outputs."""
        signature = name.encode("ascii")
        if len(slots) > 5 or not 1 <= len(signature) <= 16:
            raise ValueError("A program has up to five slots and a 1–16 character ASCII name.")
        slots = tuple(slots) + (Slot(MUTE, inputs=(), send=0),) * (5 - len(slots))
        names = {axis.axis for axis in axes}
        if not names <= {"X", "Y"} or len(axes) > 18:
            raise ValueError("Only X/Y are available here, with at most 18 mappings.")
        output = bytearray(self.preset(52))
        output[1:17] = signature.ljust(16, b"\0")
        # Start with the 52 control header, but omit its Dub Echo X/Y and modulation
        # mappings. Retain its original FX Depth and touch switch associations.
        global_controls = []
        for index in range(20):
            start = CONTROL_FIRST + index * CONTROL_SIZE
            row = output[start:start + CONTROL_SIZE]
            if row[0] in (0x4C, 0x41):
                global_controls.append(row)
        output[CONTROL_FIRST:FIRST] = bytes(FIRST - CONTROL_FIRST)
        for index, slot in enumerate(slots):
            if slot.module == CUSTOM:
                if slot.donor:
                    raise ValueError("Bit Depth initializes its own parameters.")
                record = bytearray(STRIDE)
                struct.pack_into("<H", record, 10, 24 << 8)
            elif slot.module in SUPPORTED_STOCK:
                if slot.module == MUTE:
                    record = bytearray(STRIDE)
                else:
                    donor_program, donor_slot = slot.donor
                    bounded(donor_slot, 1, 5, "donor slot")
                    start = FIRST + (donor_slot - 1) * STRIDE
                    record = bytearray(self.preset(donor_program)[start:start + STRIDE])
                    if record[0] != slot.module:
                        raise ValueError(f"Program {donor_program}, slot {donor_slot} does not contain module {slot.module}.")
            else:
                raise ValueError(f"Module {slot.module} has not been qualified for this fixture.")

            bounded(slot.send, 0, 127, "output send")
            if len(slot.inputs) > 3 or len({source for source, _ in slot.inputs}) != len(slot.inputs):
                raise ValueError("Each slot accepts up to three distinct inputs.")
            if slot.module == MUTE and (slot.inputs or slot.send):
                raise ValueError("A muted slot cannot carry audio.")
            record[:10] = bytes([slot.module, slot.send, 63, 0x40, 0, 0, 0, 0, 0, 0])
            for lane, (source, gain) in enumerate(slot.inputs):
                bounded(source, 0, index, "input source (dry or an earlier slot)")
                bounded(gain, 0, 127, "input gain")
                if source and slots[source - 1].module == MUTE:
                    raise ValueError(f"Slot {index + 1} uses muted slot {source}.")
                record[4 + 2 * lane:6 + 2 * lane] = bytes([source, gain])
            start = FIRST + index * STRIDE
            output[start:start + STRIDE] = record

        targets = set()
        for mapping in axes:
            slot = slots[bounded(mapping.slot, 1, 5, "axis target slot") - 1]
            if slot.module == MUTE:
                raise ValueError("An axis cannot target a muted slot.")
            count = 1 if slot.module == CUSTOM else self.descriptor(slot.module)[4]
            key = (mapping.slot, bounded(mapping.param, 0, count - 1, "parameter index"))
            if key in targets:
                raise ValueError("Two controls cannot overwrite the same parameter in a recipe.")
            targets.add(key)
            for endpoint in (mapping.start, mapping.end):
                if slot.module == CUSTOM:
                    bounded(endpoint, 4, 24, "bit depth endpoint")
                else:
                    bounded(endpoint, 0, 127, "factory map endpoint")
            selector = 0x42 if mapping.axis == "X" else 0x43
            global_controls.append(bytes([selector, mapping.slot - 1, mapping.param, 0]) +
                                   struct.pack("<HH", mapping.start, mapping.end) * 6)
        controls = b"".join(global_controls)
        output[CONTROL_FIRST:CONTROL_FIRST + len(controls)] = controls
        self.resources(output)
        return bytes(output)

    def bind_factory(self, recipe):
        """Use native backing addresses where executable L1 cannot be filled."""
        code = bytearray()
        for index in range(5):
            module = recipe[FIRST + index * STRIDE]
            if module == CUSTOM:
                continue  # Loader itself binds the new module directly.
            desc = self.descriptor(module)
            words = struct.unpack("<13I", desc)
            if desc[10] == 1:
                code += absolute_write(CALLBACKS + index * 8, words[6])
            if desc[10] != 1 and words[3]:
                count, start = struct.unpack("<II", self.region(words[3], 8))
                for slot, begin, end in struct.iter_unpack("<III", self.region(start, count * 12)):
                    assert slot < 150 and begin < end
                    code += absolute_write(SLOT_PARAMS + index * 600 + slot * 4, begin)
        return code

    def run(self, recipe, samples, *, xy=(0, 0), change=None, trace=False, rate=48000,
            resident=None, depth=127, standalone_init=False, release_at=None):
        self.resources(recipe)
        if resident is None:
            graph = {a: bytearray(data) for a, data in self.fixture.sections.items()}
            table, routine = MODULE_TABLE, SAMPLE_CODE
            program_sections = [(".bit_depth", routine, self.bit_depth),
                                (".descriptors", table, module_data(self.descriptors, table, routine))]
        else:
            graph = {a: bytearray(extract_region(resident.image, 2, a, len(data)))
                     for a, data in self.fixture.sections.items()}
            table, routine = resident.table, resident.routine
            program_sections = [(".resident", table, extract_region(resident.image, 2, table, resident.size))]

        def put(address, data):
            for origin, section in graph.items():
                offset = address - origin
                if 0 <= offset <= len(section) - len(data):
                    section[offset:offset + len(data)] = data
                    return
            raise ValueError(f"Unmapped test image address {address:#x}")

        put(0xE93870, struct.pack("<5I", WORK, 0xE93800, 0xE93CB0, INDEX, table))
        put(0xE93888, struct.pack("<I", {44100: 0, 48000: 1}[rate]))
        put(WORK, b"\0\0\1\0")
        put(WORK + 12, recipe)
        if resident is None:
            put(PRESET_RECORD, recipe)
        else:
            assert extract_region(resident.image, 2, PRESET_RECORD, SIZE) == recipe
        put(0xFF803198, b"\xff" * 8)
        put(0xFF8031AA, b"\xff" * 6)
        for addr in (0xFFA08078, 0xFFA082C0, 0xFFA083A4, 0xFFA083DC, 0xFFA09BC4):
            put(addr, dsp.halfwords(0x0010))
        put(0xFFA0844C, absolute_write(0xFF801F10, 0) + dsp.halfwords(0x0010))
        put(0x26A8, dsp.constant(0, 1) + dsp.halfwords(0x0010))
        put(0xFFA0340E, branch_to_fixture(0xFFA0340E, 0x51000, 0x14))
        put(0xFFA034AE, branch_to_fixture(0xFFA034AE, 0x51040, 0x20))
        frames = len(samples) // 8
        if len(samples) % 8 or frames < 1:
            raise ValueError("Expected complete stereo Q31 sample frames.")
        x, y = [bounded(v, 0, 127, "pad coordinate") for v in xy]
        if release_at is not None:
            if change is not None:
                raise ValueError("This runner accepts one touch event per render.")
            change = (release_at, x, y)
        pressure = 0 if release_at is not None else 65535
        at, next_x, next_y = change or (0xFFFFFFFF, 0, 0)
        next_x, next_y = [bounded(v, 0, 127, "pad coordinate") for v in (next_x, next_y)]
        if change is not None:
            bounded(at, 0, frames - 1, "pad event frame")
        code = bytearray(dsp.constant(14, dsp.STACK - 128))
        code += dsp.call(0xAD517C)
        if standalone_init:
            code += dsp.call(0xADEBDA)  # Same initial bus gains as the standalone callback fixture.
        code += dsp.call(0xFFA09DB0, 12000)
        code += dsp.call(0xADEE8C, 51) + self.bind_factory(recipe)
        code += dsp.constant(0, 516 * x) + dsp.constant(1, 516 * y) + dsp.constant(2, 65535)
        code += dsp.call(0xADE58E) + dsp.call(0xADE4AA, bounded(depth, 0, 127, "FX Depth"))
        code += dsp.call(0x50000)
        fields = [(CALLBACKS, 5 * 8), (WORK + 12 + FIRST, STRIDE * 5), (0x52014, 4)]
        code += dsp.readout(fields) + dsp.halfwords(0x6000, dsp.HALT)
        elf = dsp.make_elf([(".entry", dsp.ENTRY, code), (".audio", 0x50000, self.runner),
                            (".mdma", 0x51000, self.dma), (".control", 0x52000,
                             struct.pack("<7I", frames, at, 516 * next_x, 516 * next_y, trace, 0, pressure)),
                            (".pcm", 0x100000, samples)] + program_sections +
                           [(f".factory_{a:x}", a, data) for a, data in graph.items()])
        channels = 22 if trace else 2
        head = frames * channels * 4
        expected = head + sum(size for _, size in fields)
        cycle_limit = 100_000_000 + frames * 12_000
        options = dsp.SIM_OPTIONS[:-1] + (f"--watch-cycles-break={cycle_limit}", "--memory-region=0xffc00000,0x10000")
        with TemporaryDirectory(prefix="kdj-fx-sim-") as tmp:
            path = Path(tmp) / "graph.elf"
            path.write_bytes(elf)
            result = subprocess.run([self.sim, *options, str(path)], timeout=360, capture_output=True)
        if result.returncode or len(result.stdout) != expected:
            raise RuntimeError(f"Blackfin exited {result.returncode}, {len(result.stdout)}/{expected} bytes. "
                               f"{result.stderr[-1000:].decode(errors='replace')}")
        data = result.stdout
        for index in range(5):
            if recipe[FIRST + index * STRIDE] == CUSTOM:
                callback, = struct.unpack_from("<I", data, head + index * 8)
                assert callback == routine
        cycles, = struct.unpack_from("<I", data, expected - 4)
        assert cycles > 0
        return Result(data[:head], data[head + 40:head + 40 + STRIDE * 5], cycles)


def packed_frames(frames):
    return b"".join(struct.pack("<ii", l, r) for l, r in frames)


def load_recipe(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    return (data["name"],
            [Slot(row["module"], tuple(row.get("donor", ())),
                  tuple(tuple(pair) for pair in row.get("inputs", [(0, 127)])),
                  row.get("send", 127)) for row in data["slots"]],
            [Axis(**entry) for entry in data.get("axes", [])])


def slot_values(result):
    return [struct.unpack_from("<H", result.slots, i * STRIDE + 10)[0] for i in range(5)]


def traced(result):
    return list(struct.iter_unpack("<22i", result.pcm))


def quantized(value, bits):
    shift = 32 - bits
    sign = -1 if value < 0 else 1
    return sign * ((abs(value) >> shift) << shift)


def check_quantization(engine):
    rng = random.Random(45106)
    frames = [(0, 0)] * 128
    frames.extend((rng.randrange(-(1 << 31), 1 << 31), rng.randrange(-(1 << 31), 1 << 31))
                  for _ in range(2048))
    recipe = engine.compile("GZ Bit Depth", [Slot(CUSTOM)], [Axis("X", 1, 0, 4, 24)])
    results = []
    for rate in (44100, 48000):
        outcome = engine.run(recipe, packed_frames(frames), xy=(127, 0), change=(1024, 0, 0),
                             trace=True, rate=rate)
        assert slot_values(outcome)[0] == 4 * 256
        for i, row in enumerate(traced(outcome)):
            bits = 24 if i < 1024 else 4
            assert tuple(quantized(x, bits) for x in row[2:4]) == row[4:6], (rate, i, row[:6])
        results.append(outcome.peak_cycles)
    return {"frames_checked": len(frames) * 2, "rates": [44100, 48000], "max_virtual_cycles": max(results)}


def check_routes(engine):
    initial = [(0, 0)] * 256 + [(0x108E0000, -0x10BC0000)] + [(0, 0)] * 2047
    pcm = packed_frames(initial)
    chain = [Slot(CUSTOM, inputs=((i, 127),), send=127 if i == 4 else 0) for i in range(5)]
    outcome = engine.run(engine.compile("Five in series", chain, []), pcm, trace=True)
    series = traced(outcome)
    first_output = [next(i for i, row in enumerate(series) if any(row[4 + slot * 4:6 + slot * 4]))
                    for slot in range(5)]
    assert first_output == list(range(first_output[0], first_output[0] + 5))

    branches = [Slot(CUSTOM, send=0), Slot(CUSTOM, send=0),
                Slot(CUSTOM, inputs=((1, 111),), send=0), Slot(CUSTOM, inputs=((2, 107),), send=68),
                Slot(CUSTOM, inputs=((1, 43), (2, 41), (3, 39)), send=59)]
    branch_result = engine.run(engine.compile("Parallel paths", branches, []), pcm, trace=True)
    mixed = traced(branch_result)
    for remove in range(3):
        alternate = branches[:-1] + [Slot(CUSTOM, inputs=tuple(pair for i, pair in enumerate(branches[-1].inputs)
                                                               if i != remove), send=59)]
        rows = traced(engine.run(engine.compile("One lane removed", alternate, []), pcm, trace=True))
        assert all(a[2:18] == b[2:18] for a, b in zip(mixed, rows))
        assert any(a[18:20] != b[18:20] for a, b in zip(mixed, rows))
        assert any(a[:2] != b[:2] for a, b in zip(mixed, rows))
    for remove in (3, 4):
        alternate = list(branches)
        chosen = alternate[remove]
        alternate[remove] = Slot(chosen.module, chosen.donor, chosen.inputs, 0)
        rows = traced(engine.run(engine.compile("One send removed", alternate, []), pcm, trace=True))
        assert all(a[2:] == b[2:] for a, b in zip(mixed, rows))
        assert any(a[:2] != b[:2] for a, b in zip(mixed, rows))
    try:
        engine.compile("Loop refused", [Slot(CUSTOM, inputs=((1, 127),))], [])
    except ValueError as error:
        assert "input source" in str(error)
    else:
        raise AssertionError("Existing configuration must reject an unqualified cyclic route.")
    return {"first_signal_frames_in_series": first_output, "three_input_paths": True, "two_output_sends": True,
            "max_virtual_cycles": max(outcome.peak_cycles, branch_result.peak_cycles)}


def check_bypass(engine):
    samples = packed_frames([(0, 0)] * 3000 + [(0x02800000, -0x05000000)] * 64 + [(0, 0)] * 2048)
    custom = engine.compile("GZ Bit Depth", [Slot(CUSTOM)], [Axis("X", 1, 0, 4, 24)])
    empty = engine.compile("Empty rack", [], [])
    dry = [engine.run(preset, samples, xy=(127, 0), depth=0).pcm
           for preset in (custom, empty, engine.preset(52))]
    assert any(dry[0]) and dry[0] == dry[1] == dry[2]
    audible = engine.run(custom, samples, xy=(127, 0), depth=127).pcm
    assert dry[0] != audible
    return {"identical_frames_at_zero_fx_depth": len(dry[0]) // 8, "full_depth_changes_pcm": True}


def builtin_drum(rate):
    if rate != 48000:
        raise ValueError("Built-in drum runs at 48 kHz. Use --input for 44.1 kHz PCM.")
    return drum_loop()


def read_pcm(path):
    with wave.open(str(path), "rb") as wav:
        rate, width, channels = wav.getframerate(), wav.getsampwidth(), wav.getnchannels()
        if rate not in (44100, 48000) or width not in (2, 3) or channels not in (1, 2):
            raise ValueError("Use mono or stereo 16/24-bit PCM WAV at 44.1 or 48 kHz.")
        if not 0 < wav.getnframes() <= 12 * rate:
            raise ValueError("This offline audition supports WAV excerpts up to 12 seconds.")
        data = wav.readframes(wav.getnframes())
    step = width * channels
    if len(data) % step:
        raise ValueError("Truncated PCM frame.")
    decoded = (int.from_bytes(data[i:i + width], "little", signed=True) << (32 - 8 * width)
               for i in range(0, len(data), width))
    if channels == 2:
        frames = zip(decoded, decoded)
    else:
        frames = ((sample, sample) for sample in decoded)
    return rate, bytes(rate // 4 * 8) + packed_frames(frames) + bytes(rate * 8)


def audition(engine, args):
    name, slots, axes = load_recipe(args.recipe)
    preset = engine.compile(name, slots, axes)
    rate, source = read_pcm(args.input) if args.input else (48000, builtin_drum(48000))
    output = engine.run(preset, source, xy=(args.x, args.y), rate=rate)
    pcm = output.pcm[rate // 4 * 8:]
    peak = max(abs(n) for n, in struct.iter_unpack("<i", pcm))
    if peak == 0:
        raise RuntimeError("The recipe produced digital silence with this input.")
    if peak >= PCM_LIMIT:
        print("The original DSP reached its output limit. Reduce the source or recipe sends to compare cleanly.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_wav(args.output, pcm, .85 * PCM_LIMIT / peak, rate=rate)
    print(f"{name} | {len(pcm) / (8 * rate):.2f}s | peak graph cost {output.peak_cycles} simulated cycles")
    print(json.dumps(engine.resources(preset)))


def verify(engine, *, long_run):
    quantization = check_quantization(engine)
    routes = check_routes(engine)
    bypass = check_bypass(engine)
    name, slots, axes = load_recipe(LAB / "crush_echo.json")
    forwards = engine.compile(name, slots, axes)
    reverse_slots = (
        Slot(35, (52, 2), send=0),
        Slot(CUSTOM, inputs=((1, 127),), send=0),
        Slot(9, (52, 1), inputs=((2, 127),)),
    )
    reverse = engine.compile("Echo Crush", reverse_slots, [Axis("X", 2, 0, 6, 24),
                                                          Axis("Y", 1, 11, 48, 72)])
    sequence = packed_frames([(0, 0)] * 4000 +
                             [(0x05200000, -0x06100000)] * 16 + [(0, 0)] * 35000)
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(engine.run, preset, sequence, xy=(96, 105), trace=True)
                   for preset in (engine.preset(52), forwards, reverse)]
        factory, forward, backward = [future.result() for future in futures]
    forward_rows = traced(forward)
    backward_rows = traced(backward)
    for rows in (forward_rows, backward_rows):
        assert all(any(any(row[start:start + 2]) for row in rows) for start in (4, 8, 12))
    assert forward.pcm != backward.pcm
    assert any(row[0] or row[1] for row in forward_rows[14000:])
    assert any(row[0] or row[1] for row in backward_rows[14000:])
    result = {"bit_depth": quantization, "routing": routes, "bypass": bypass,
              "stock_dub_echo_max_virtual_cycles": factory.peak_cycles,
              "filter_crush_echo_max_virtual_cycles": forward.peak_cycles,
              "echo_crush_filter_max_virtual_cycles": backward.peak_cycles,
              "filter_crush_echo_resources": engine.resources(forwards)}
    if long_run:
        rng = random.Random(52045)
        pcm = packed_frames((rng.randrange(-0x03000000, 0x03000000), rng.randrange(-0x03000000, 0x03000000))
                            for _ in range(48000 * 6))
        rendered = engine.run(forwards, pcm, xy=(127, 20), change=(48000 * 2, 0, 127))
        peak = max(abs(n) for n, in struct.iter_unpack("<i", rendered.pcm))
        assert slot_values(rendered)[1] == 6 * 256 and 0 < peak < PCM_LIMIT
        result["continuous_48k_test"] = {"frames": 48000 * 6, "clipped_samples": 0,
                                         "peak_virtual_cycles": rendered.peak_cycles,
                                         "pcm_sha256": hashlib.sha256(rendered.pcm).hexdigest()}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sim", required=True, type=Path)
    parser.add_argument("--assembler", required=True, type=Path)
    parser.add_argument("--objcopy", required=True, type=Path)
    parser.add_argument("--recipe", type=Path, help="render an editable JSON recipe instead of running the tests")
    parser.add_argument("--input", type=Path, help="optional short PCM WAV, otherwise use the built-in drum loop")
    parser.add_argument("--output", type=Path, help="WAV for --recipe, or JSON results for the verification")
    parser.add_argument("--x", type=int, default=30)
    parser.add_argument("--y", type=int, default=105)
    parser.add_argument("--long", action="store_true", help="also run six seconds of continuous mixed-module audio")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Run without -O to retain the validation checks.")
    engine = Engine(args.sim, args.assembler, args.objcopy)
    if args.recipe:
        if not args.output or args.output.suffix.lower() != ".wav":
            parser.error("--recipe requires --output with a .wav filename")
        audition(engine, args)
    else:
        results = json.dumps(verify(engine, long_run=args.long), indent=2) + "\n"
        print(results, end="", flush=True)
        if args.output:
            args.output.write_text(results, encoding="utf-8")
