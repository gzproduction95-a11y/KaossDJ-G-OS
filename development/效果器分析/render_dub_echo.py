"""Render preset 52 with original Blackfin audio instructions and synchronous MDMA."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import math
from pathlib import Path
import random
import struct
import subprocess
from tempfile import TemporaryDirectory
import wave

from check_dub_echo import Fixture, WORK
from read_fx import HERE, INDEX, dsp, extract_region

RATE = 48000
WARMUP = 12000
RELEASE = 2 * RATE
AFTER = 67200
X, Y = 106, 116
SAMPLE_LIMIT = (1 << 31) - 1


@dataclass(frozen=True)
class Take:
    name: str
    lower_feedback: bool
    release: bool


TAKES = (
    Take("01 原版 松手", False, True),
    Take("02 低反馈 松手", True, True),
    Take("03 原版 按住对照", False, False),
)


def assemble(source, assembler, objcopy, folder):
    obj = folder / (source.stem + ".o")
    binary = folder / (source.stem + ".bin")
    subprocess.run([assembler, "-o", str(obj), str(source)], check=True, capture_output=True)
    subprocess.run([objcopy, "-O", "binary", "-j", ".text", str(obj), str(binary)],
                   check=True, capture_output=True)
    return binary.read_bytes()


def absolute_write(address, value):
    return dsp.constant(0, value) + dsp.constant(9, address) + dsp.halfwords(0x9308)


def branch_to_fixture(address, target, span):
    displacement = ((target - address) & 0xFFFFFFFF) >> 1
    assert (target - address) % 2 == 0
    assert ((target - address + 2 ** 31) % 2 ** 32 - 2 ** 31) in range(-2 ** 24, 2 ** 24)
    opcode = dsp.halfwords(0xE300 | ((displacement >> 16) & 0xFF), displacement & 0xFFFF)
    return opcode + bytes(span - len(opcode))


def render(fixture, helpers, pcm, take, *, warmup=WARMUP, release_after=RELEASE):
    image = {a: bytearray(data) for a, data in fixture.sections.items()}

    def put(address, data):
        for origin, region in image.items():
            offset = address - origin
            if 0 <= offset <= len(region) - len(data):
                region[offset:offset + len(data)] = data
                return
        raise ValueError(f"Unmapped image address {address:#010x}")

    put(0xE93870, struct.pack("<5I", WORK, 0xE93800, 0xE93CB0, INDEX, 0xAD6948))
    put(0xE93888, struct.pack("<I", 1))
    put(WORK, bytes([0, 0, 1, 0]))
    put(WORK + 12, fixture.preset)
    put(0xFF803198, b"\xff" * 8)
    put(0xFF8031AA, b"\xff" * 6)
    if take.lower_feedback:
        for bank in range(6):
            offset = 0x126 + 4 * bank
            assert fixture.preset[offset:offset + 4] == struct.pack("<HH", 50, 78)
            put(fixture.preset_address + offset, struct.pack("<HH", 42, 64))

    # OS waits and locks are serviced serially. The audio worker in this fixture
    # runs continuously after setup. The touch release request runs in that worker.
    for address in (0xFFA08078, 0xFFA082C0, 0xFFA083A4, 0xFFA083DC):
        put(address, dsp.halfwords(0x0010))
    put(0xFFA0844C, absolute_write(0xFF801F10, 0) + dsp.halfwords(0x0010))
    put(0x26A8, dsp.constant(0, 1) + dsp.halfwords(0x0010))
    # The simulator cannot fill executable L1 with CPU data stores. Keep the
    # per-effect code at its original backing address and bind those entry points.
    put(0xFFA09BC4, dsp.halfwords(0x0010))
    put(0xFFA0340E, branch_to_fixture(0xFFA0340E, 0x51000, 0x14))
    put(0xFFA034AE, branch_to_fixture(0xFFA034AE, 0x51040, 0x20))

    code = bytearray(dsp.constant(14, dsp.STACK - 128))
    code += dsp.call(0xAD517C)  # Factory FX graph and memory setup
    code += dsp.call(0xFFA09DB0, 12000)  # 120.00 BPM
    code += dsp.call(0xADEE8C, 51)  # Factory preset loader, zero-based index
    code += absolute_write(0xFF80083C, 0xB1C644)  # St Filter callback
    helper_table = extract_region(dsp.DUMP.read_bytes(), 2, 0xB1409C, 60)
    for slot, entry, end in struct.iter_unpack("<III", helper_table):
        assert 43 <= slot <= 47 and entry < end
        code += absolute_write(0xFF8013FC + 4 * slot, entry)
    code += dsp.constant(0, 516 * X) + dsp.constant(1, 516 * Y) + dsp.constant(2, 0xFFFF)
    code += dsp.call(0xADE58E)  # Press at the same coordinates every take
    code += dsp.call(0xADE4AA, 127)  # Original FX Depth path at maximum
    code += dsp.call(0x50000)
    code += dsp.readout([(0x52010, 4), (WORK + 0x2EE + 22, 2), (0xFF80143C, 8)])
    code += dsp.halfwords(0x6000, dsp.HALT)

    frames = len(pcm) // 8
    release_at = warmup + release_after if take.release else 0xFFFFFFFF
    setup = struct.pack("<5I", frames, release_at, X * 516, Y * 516, 0)
    elf = dsp.make_elf([
        (".start", dsp.ENTRY, code), (".render", 0x50000, helpers[0]),
        (".mdma", 0x51000, helpers[1]), (".settings", 0x52000, setup),
        (".drums", 0x100000, pcm),
    ] + [(f".factory_{address:x}", address, data) for address, data in image.items()])
    options = dsp.SIM_OPTIONS[:-1] + ("--watch-cycles-break=900000000", "--memory-region=0xffc00000,0x10000")
    with TemporaryDirectory(prefix="kdj-dub-echo-") as tmp:
        path = Path(tmp) / "render.elf"
        path.write_bytes(elf)
        result = subprocess.run([fixture.simulator, *options, str(path)], capture_output=True, timeout=360)
    expected_bytes = len(pcm) + 14
    if result.returncode or len(result.stdout) != expected_bytes:
        raise RuntimeError(f"{take.name}: sim exit {result.returncode}, bytes {len(result.stdout)}/{expected_bytes}, "
                           f"{result.stderr[-1000:].decode(errors='replace')}")
    request, parameter, left, right = struct.unpack("<IHII", result.stdout[-14:])
    raw_feedback = (42 * 256 + Y * (22 * 256) // 127 if take.lower_feedback
                    else 50 * 256 + Y * (28 * 256) // 127)
    assert (request, parameter) == (0x0F if take.release else 0, raw_feedback)
    assert left == right and left > 0
    print(f"{take.name}: feedback {parameter / 256:.3f}, coefficient {left / 2**31:.4f}, release {request:#04x}",
          flush=True)
    return result.stdout[warmup * 8:-14]


def drum_loop():
    """Synthesize a fixed original stereo drum loop at 120 BPM."""
    rng = random.Random(52106)
    left = [0.0] * RELEASE
    right = [0.0] * RELEASE

    def hit(kind, beat, level, pan):
        start = round(beat * 0.5 * RATE)
        length = {"kick": .23, "snare": .185, "hat": .070}[kind]
        phase, prev = 0.0, 0.0
        for i in range(min(round(length * RATE), RELEASE - start)):
            t = i / RATE
            noise = rng.uniform(-1.0, 1.0)
            if kind == "kick":
                phase += math.tau * (49 + 108 * math.exp(-t / .016)) / RATE
                value = .83 * math.sin(phase) * math.exp(-t / .052) + .11 * noise * math.exp(-t / .004)
            elif kind == "snare":
                value = (.46 * (noise - .35 * prev) * math.exp(-t / .041) +
                         .27 * math.sin(math.tau * 185 * t) * math.exp(-t / .024))
            else:
                value = .30 * (noise - prev) * math.exp(-t / .016)
            prev = noise
            value *= min(1, i / 12) * max(0, min(1, (length - t) / .01)) * level
            left[start + i] += value * (1 - pan)
            right[start + i] += value * (1 + pan)

    for beat, level in [(0, .94), (.75, .54), (2, .91), (2.5, .45)]:
        hit("kick", beat, level, 0)
    for beat in (1, 3):
        hit("snare", beat, .78, -.06)
    for i in range(8):
        hit("hat", i * .5 + (.028 if i % 2 else 0), .50 if i % 2 == 0 else .32, .35 if i % 3 else -.30)
    hit("snare", 3.75, .43, .05)
    data = bytearray((WARMUP + RELEASE + AFTER) * 8)
    for i, (l, r) in enumerate(zip(left, right), WARMUP):
        struct.pack_into("<ii", data, i * 8, round(l * SAMPLE_LIMIT * .42), round(r * SAMPLE_LIMIT * .42))
    return bytes(data)


def rms(pcm, start, stop):
    values = list(struct.iter_unpack("<i", pcm[start * 8:stop * 8]))
    energy = sum(value * value for (value,) in values)
    return math.sqrt(energy / len(values)) / 2**31


def db(value):
    return 20 * math.log10(value) if value else float("-inf")


def write_wav(path, pcm, gain, *, rate=RATE):
    data = bytearray()
    for (value,) in struct.iter_unpack("<i", pcm):
        scaled = max(-(1 << 23), min((1 << 23) - 1, round(value * gain / 256)))
        data.extend(scaled.to_bytes(3, "little", signed=True))
    with wave.open(str(path), "wb") as output:
        output.setparams((2, 3, rate, 0, "NONE", "not compressed"))
        output.writeframes(data)


def finish(folder, source, results):
    stock, low, pressed = results
    assert all(len(data) == (RELEASE + AFTER) * 8 for data in results)
    assert stock[:RELEASE * 8] == pressed[:RELEASE * 8]
    assert stock != low and stock != pressed
    for audio in results:
        assert rms(audio, RELEASE, RELEASE + 12000) > 0, "Expected nonzero output after release"
    assert rms(low, RELEASE, RELEASE + 12000) < rms(stock, RELEASE, RELEASE + 12000)

    windows = []
    for a, b in [(0, 12000), (12000, 24000), (24000, 48000), (48000, 67200)]:
        levels = [db(rms(take, RELEASE + a, RELEASE + b)) for take in results]
        windows.append((a / RATE, b / RATE, *levels))
    print("Tail windows seconds, RMS dBFS in the raw output:", windows)

    folder.mkdir(parents=True, exist_ok=True)
    peak = max(abs(sample) for pcm in results for (sample,) in struct.iter_unpack("<i", pcm))
    assert peak < SAMPLE_LIMIT, f"Native output clips at {peak}"
    peak = max(peak, max(abs(sample) for (sample,) in struct.iter_unpack("<i", source)))
    gain = .85 * SAMPLE_LIMIT / peak
    for take, pcm in zip(TAKES, results):
        write_wav(folder / (take.name + ".wav"), pcm, gain)
    write_wav(folder / "00 输入鼓声.wav", source[WARMUP * 8:], gain)
    write_wav(folder / "04 连续对比 先原版后低反馈.wav", stock + bytes(RATE * 8 // 2) + low, gain)
    csv_path = folder / "尾音测量.csv"
    csv_path.write_text("after_release_start_s,after_release_end_s,stock_release_dbfs,lower_feedback_release_dbfs,"
                        "stock_held_dbfs\n" + "".join(",".join(f"{value:.4f}" for value in row) + "\n"
                                                   for row in windows), encoding="utf-8")


def verify_second_hit(fixture, helpers, folder):
    """Measure an isolated hit arriving 200 ms after pad-up, with a held control."""
    warmup, release_after, after = 6000, 24000, 38400
    pcm = bytearray((warmup + release_after + after) * 8)
    for frame in (warmup + release_after - 6000, warmup + release_after + 9600):
        struct.pack_into("<ii", pcm, frame * 8, 0x18000000, 0x20000000)
    with ThreadPoolExecutor(max_workers=2) as pool:
        takes = [pool.submit(render, fixture, helpers, pcm, TAKES[i],
                             warmup=warmup, release_after=release_after) for i in (0, 2)]
        released, held = [take.result() for take in takes]
    stop = int(.21 * RATE) + release_after
    assert released[:stop * 8] == held[:stop * 8]
    rows = []
    for start, end in [(0, .20), (.20, .21), (.21, .36), (.36, .50), (.50, .80)]:
        lo, hi = release_after + round(start * RATE), release_after + round(end * RATE)
        rows.append((start, end, db(rms(released, lo, hi)), db(rms(held, lo, hi))))
    assert all(5 < held_db - released_db < 9 for _, _, released_db, held_db in rows[2:])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "松手后新鼓点测量.csv").write_text(
        "after_release_start_s,after_release_end_s,release_dbfs,held_dbfs\n" +
        "".join(",".join(f"{value:.4f}" for value in row) + "\n" for row in rows),
        encoding="utf-8")
    print("The initial transient matches. Pad-up reduces the following echo by 6–7 dB.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sim", type=Path, required=True)
    parser.add_argument("--assembler", type=Path, required=True)
    parser.add_argument("--objcopy", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--release-probe", action="store_true", help="only measure a new hit after pad-up")
    args = parser.parse_args()
    fixture = Fixture(args.sim)
    with TemporaryDirectory(prefix="kdj-dub-helpers-") as tmp:
        helpers = tuple(assemble(HERE / name, args.assembler, args.objcopy, Path(tmp))
                        for name in ("dub_echo_render.S", "dub_echo_mdma.S"))
    if args.release_probe:
        verify_second_hit(fixture, helpers, args.output)
        return
    source = drum_loop()
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(render, fixture, helpers, source, take) for take in TAKES]
        results = [future.result() for future in futures]
    finish(args.output, source, results)


if __name__ == "__main__":
    main()
