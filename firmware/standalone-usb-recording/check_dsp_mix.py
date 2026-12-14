"""Run factory Blackfin mixer and Master output instructions with tagged deck samples."""

import argparse
import struct
import subprocess
import tempfile
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

from extract_dsp_region import extract_region

ROOT = Path(__file__).resolve().parent.parent
DUMP = ROOT / "incoming/KAOSS-DJ_SPI_000000-0EFFFF_c22015.bin"
DUMP_SHA = "efc8c62bd4dec34561f5abf87ceaa9c6a5e722b646eb52692f507184c2ae0a45"
ENTRY = 0x20000
FX_IO = 0x27000
STACK = 0x30000
OBJECT = 0xFF803D90
HALT = 0xF8C4
# Distinct stereo tags in four frames. Values stay clear of the native limiter.
A = (0x01000000, -0x00900000, 0x00B00000, 0x00500000,
     -0x00D00000, 0x00400000, 0x00300000, -0x00800000)
B = (-0x00400000, 0x00C00000, 0x00200000, -0x00A00000,
     0x00900000, 0x00600000, -0x00500000, -0x00300000)
SILENCE = (0,) * 8
REGIONS = ((0xAD5130, 0x42), (0xAD5928, 0x10), (0xAD62FC, 0x34),
           (0xAE0984, 0x1A6), (0xB106EA, 0x52), (0xB10C60, 0x38A), (0xE80000, 0x21754),
           (0xFF800000, 0x3FA0), (0xFF900000, 0x3F70), (0xFFA00000, 0xC000))
OUTPUTS = ((0xFF900040, 32), (0xFF900060, 32), (0xFF8000C0, 64),
           (0xFF800240, 64), (0xFF803C0C, 4), (0xFF803BEC, 4))
SIM_OPTIONS = ("--environment=virtual", "--model=bf527",
               "--memory-region=0xff800000,0x10000", "--memory-region=0xff900000,0x10000",
               "--memory-region=0xffa00000,0x10000", "--watch-cycles-break=200000")


def halfwords(*ops):
    return struct.pack(f"<{len(ops)}H", *ops)


def constant(reg, value):
    # D0..7 = 0..7, P0..5 = 8..13, SP = 14.
    value &= 0xFFFFFFFF
    return halfwords(0xE100 + reg, value & 0xFFFF, 0xE140 + reg, value >> 16)


def call(address, r0=None):
    return ((constant(0, r0) if r0 is not None else b"") +
            constant(9, address) + halfwords(0x0061))  # CALL (P1)


def patch_words(image, origin, address, words):
    struct.pack_into(f"<{len(words)}I", image, address - origin,
                     *(x & 0xFFFFFFFF for x in words))


def make_elf(sections):
    """Small ELF32 executable. Each named memory image has a load header and section."""
    names = b"\0" + b"".join(name.encode() + b"\0" for name, _, _ in sections)
    names += b".shstrtab\0"
    offset = 52 + 32 * len(sections)
    programs = bytearray()
    headers = bytearray(40)
    contents = bytearray()
    for name, addr, data in sections:
        padding = (-offset) % 4
        contents.extend(b"\0" * padding)
        offset += padding
        programs.extend(struct.pack("<8I", 1, offset, addr, addr, len(data), len(data), 7, 4))
        headers.extend(struct.pack("<10I", names.index(name.encode() + b"\0"), 1,
                                   7, addr, offset, len(data), 0, 0, 4, 0))
        contents.extend(data)
        offset += len(data)
    headers.extend(struct.pack("<10I", names.index(b".shstrtab"), 3, 0, 0,
                               offset, len(names), 0, 0, 1, 0))
    contents.extend(names)
    contents.extend(b"\0" * (-(offset + len(names)) % 4))
    ident = b"\x7fELF" + bytes((1, 1, 1)) + bytes(9)
    head = struct.pack("<16sHHIIIIIHHHHHH", ident, 2, 106, 1, ENTRY, 52,
                       52 + len(programs) + len(contents), 0, 52, 32,
                       len(sections), 40, len(sections) + 2, len(sections) + 1)
    return head + programs + contents + headers


def tremolo_setup(stock, low, phase):
    """Bind an original effect descriptor to the mixer test without the preset loader."""
    context, state, parameters = 0x27100, 0x27200, 0x27400
    entry = struct.unpack("<13I", stock[0xAD62FC])
    name_offset = entry[0] - 0xE80000
    assert stock[0xE80000][name_offset:].split(b"\0", 1)[0] == b"St Tremolo"
    definition = stock[0xB10C60]
    count, callback_list = struct.unpack_from("<II", definition, entry[3] - 0xB10C60)
    assert count == 4
    # The factory descriptors specify a destination index and a stock code span.
    # Address those same instructions in place instead of relocating them to cache.
    for index in range(count):
        slot, start, end = struct.unpack_from("<III", definition, callback_list - 0xB10C60 + 12 * index)
        assert start < end and 20 <= slot <= 23
        patch_words(low, ENTRY, parameters + 4 * slot, [start])
    patch_words(low, ENTRY, context, [FX_IO, state, parameters])
    patch_words(low, ENTRY, state, [0x10000, 0x7FFFFFFF, 0x7FFFFFFF, 0, phase])
    # The per-effect convention writes L/R at +8/+C; the outer effect engine
    # presents them at +10/+14. This fixture adapter only calls and copies.
    adapter = halfwords(0xE800, 3) + call(entry[6], context) + constant(9, FX_IO)
    adapter += halfwords(0xA088, 0xA0C9, 0xB108, 0xB149, 0xE801, 0, 0x0010)
    setup = constant(1, 0) + call(entry[8], context)
    return adapter, setup


def initialize(stock, a, b, route, master, swapped, tremolo_phase):
    regions = {addr: bytearray(data) for addr, data in stock.items()}
    sram = regions[0xFF800000]
    audio = regions[0xFF900000]

    # Each deck's pair of pre/post deck-processing buffers carries the same tag.
    # Deck EQ/trim and ADC transport take place upstream of these inputs.
    for address, words in ((0xFF903464, a), (0xFF903484, b),
                           (0xFF9034A4, a), (0xFF9034C4, b)):
        patch_words(audio, 0xFF900000, address, words)
    patch_words(sram, 0xFF800000, OBJECT, (0, 0, 0xFF8000C0, 0xFF800240, 0, 0, FX_IO))
    patch_words(sram, 0xFF800000, 0xFF803B74, (route,))

    low = bytearray(STACK - ENTRY)
    prog = bytearray(constant(14, STACK - 0x40))
    if tremolo_phase is None:
        # Replace the selected engine by pass-through or a marked stereo swap.
        adapter = constant(9, FX_IO) + halfwords(0x9108, 0xA049)
        adapter += halfwords(0xB109, 0xB148) if swapped else halfwords(0xB108, 0xB149)
        adapter += halfwords(0x0010)
    else:
        assert not swapped
        adapter, setup = tremolo_setup(stock, low, tremolo_phase)
        prog += setup
    regions[0xFFA00000][0x3276:0x3276 + len(adapter)] = adapter
    prog += call(0xE9D308)  # factory mix coefficients and smoothing pointers
    prog += call(0xE9D3B0, 64)  # factory crossfader at center
    # Seed the current mixer coefficients to their same control targets. This
    # models controls already settled before the capture instead of a cold fade-in.
    for target, active in zip(range(0xFF803B24, 0xFF803B34, 4),
                              range(0xFF803AE4, 0xFF803AF4, 4)):
        prog += constant(9, target) + halfwords(0x9108)
        prog += constant(9, active) + halfwords(0x9308)
    prog += call(0xE9DADA)  # factory Master smoothing parameters, channel processor
    prog += call(0xE9DAC0, master)  # factory CC 16 gain table
    prog += constant(9, 0xFF803C0C) + halfwords(0x9108)
    prog += constant(9, 0xFF803BEC) + halfwords(0x9308)
    prog += call(0xE9E0D0)  # auxiliary mix/monitor coefficients and pointers
    return low, prog, regions


def readout(fields):
    prog = bytearray()
    for address, size in fields:
        prog += constant(9, address)
        prog += halfwords(0x9808, 0xF880) * size  # R0=B[P1++] (Z); OUTC R0
    return prog


def fixture(stock, a, b, route, master, swapped, *, after_master=b"", tremolo_phase=None):
    low, prog, regions = initialize(stock, a, b, route, master, swapped, tremolo_phase)
    prog += call(0xE9E3FC, OBJECT)  # factory route + FX + mix block
    prog += call(0xE9E63E, OBJECT)  # factory Master + SPORT buffer writes
    prog += after_master
    prog += readout(OUTPUTS)
    prog += halfwords(0x6000, HALT)
    low[:len(prog)] = prog
    return make_elf([(".harness", ENTRY, low)] +
                    [(f".dsp_{addr:x}", addr, data) for addr, data in regions.items()])


def run_elf(sim, options, elf, wanted):
    with tempfile.TemporaryDirectory(prefix="kaoss-dsp-mix-") as tmp:
        path = Path(tmp) / "mix.elf"
        path.write_bytes(elf)
        result = subprocess.run([sim, *options, str(path)], capture_output=True, timeout=12)
    if result.returncode or len(result.stdout) != wanted:
        raise RuntimeError(f"sim exit={result.returncode}, output={len(result.stdout)}/{wanted}, "
                           f"stderr={result.stderr[-500:]!r}, stdout prefix={result.stdout[:100]!r}")
    return result.stdout


def execute(sim, options, stock, a, b, route, master, swapped, *, after_master=b"", tremolo_phase=None):
    elf = fixture(stock, a, b, route, master, swapped, after_master=after_master, tremolo_phase=tremolo_phase)
    values = struct.unpack("<50i", run_elf(sim, options, elf, sum(size for _, size in OUTPUTS)))
    return values[:8], values[8:16], values[16:32], values[32:48], values[48:]


class ContinuousMix(NamedTuple):
    pre: tuple
    post: tuple
    sport0: tuple
    targets: tuple
    gains: tuple
    phases: tuple
    sport1_primary: tuple


def continuous_mix(sim, options, stock, deck_a, deck_b, masters, *, route=3,
                   tremolo_phase=0x10000000, after_master=b""):
    """Run consecutive four-frame blocks in one CPU instance, issuing CC16 on changes."""
    count = len(masters)
    if not count or len(deck_a) != 8 * count or len(deck_b) != 8 * count:
        raise ValueError("each four-frame block requires eight interleaved words from each deck")
    if any(not 0 <= value <= 127 for value in masters) or route not in range(4):
        raise ValueError("invalid Master control value or route")
    low, setup, regions = initialize(stock, SILENCE, SILENCE, route, masters[0], False, tremolo_phase)
    fields = [(0xFF900040, 32), (0xFF900060, 32), (0xFF8000C0, 64),
              (0xFF803C0C, 4), (0xFF803BEC, 4), (0x27210, 4), (0xFF800240, 64)]
    record = struct.Struct("<32i3I16i")
    data_addr = 0x01000000
    code_addr = data_addr + 64 * count
    report_addr = ENTRY + 0x1000
    low[:len(setup) + 10] = setup + constant(9, code_addr) + halfwords(0x0051)  # JUMP (P1)
    report = readout(fields) + halfwords(0x0010)  # RTS
    low[report_addr - ENTRY:report_addr - ENTRY + len(report)] = report
    inputs = bytearray()
    loop = bytearray()
    previous = masters[0]
    for i, control in enumerate(masters):
        for words, first, second in ((deck_a, 0xFF903464, 0xFF9034A4), (deck_b, 0xFF903484, 0xFF9034C4)):
            loop += constant(9, data_addr + len(inputs)) + constant(8, first) + constant(10, second)
            # R0=[P1++]; [P0++]=R0; [P2++]=R0. Only upstream deck inputs change.
            loop += halfwords(0x9008, 0x9200, 0x9210) * 8
            inputs += struct.pack("<8i", *words[8*i:8*i+8])
        if control != previous:
            loop += call(0xE9DAC0, control)
            previous = control
        loop += call(0xE9E3FC, OBJECT) + call(0xE9E63E, OBJECT) + after_master + call(report_addr)
    loop += halfwords(0x6000, HALT)
    elf = make_elf([(".harness", ENTRY, low), (".stream", data_addr, inputs + loop)] +
                   [(f".dsp_{addr:x}", addr, data) for addr, data in regions.items()])
    # Retain the same maximum instruction budget per block as the one-block test.
    options = [f"--watch-cycles-break={200000 * count}" if arg == SIM_OPTIONS[-1] else arg for arg in options]
    raw = run_elf(sim, options, elf, record.size * count)
    pre, post, sport0, targets, gains, phases, sport1 = [], [], [], [], [], [], []
    for values in record.iter_unpack(raw):
        pre.extend(values[:8])
        post.extend(values[8:16])
        sport0.extend(values[17:32:2])
        targets.append(values[32])
        gains.append(values[33])
        phases.append(values[34])
        sport1.extend(values[35::2])
    return ContinuousMix(*(tuple(x) for x in (pre, post, sport0, targets, gains, phases, sport1)))


def check_continuous(sim, options, stock):
    controls = [127] * 8 + [0] * 64 + [127] * 24
    n = len(controls)
    # Two different tags, with independent block-to-block changes in polarity.
    a = tuple(x if i % 5 else -x for i in range(n) for x in A)
    b = tuple(x if i % 3 else -x for i in range(n) for x in B)
    fixed = [127] * n
    base = continuous_mix(sim, options, stock, a, b, fixed)
    ramp = continuous_mix(sim, options, stock, a, b, controls)
    assert ramp.post == ramp.sport0 and base.post == base.sport0
    assert not any(ramp.sport1_primary)
    assert ramp.pre == base.pre and ramp.phases == base.phases
    assert len(set(ramp.phases)) == n
    prefix = continuous_mix(sim, options, stock, a[:96], b[:96], controls[:12])
    assert prefix.post == ramp.post[:96] and prefix.phases == ramp.phases[:12]

    a_only = continuous_mix(sim, options, stock, a, (0,) * len(b), fixed)
    b_only = continuous_mix(sim, options, stock, (0,) * len(a), b, fixed)
    for combined, left, right in ((base.pre, a_only.pre, b_only.pre), (base.post, a_only.post, b_only.post)):
        assert any(left) and any(right)
        assert max(abs(x-y-z) for x, y, z in zip(combined, left, right)) < 64

    assert ramp.targets == tuple(0x7FFFFFFF if x else 0 for x in controls)
    assert ramp.post[:66] == base.post[:66]  # includes first stereo frame after the change
    next_ratio = ramp.post[66] / base.post[66]
    assert 0.9920 < next_ratio < 0.9924
    gains = ramp.gains
    assert all(x > y for x, y in zip(gains[7:71], gains[8:72]))
    assert all(x < y for x, y in zip(gains[71:95], gains[72:96]))
    assert all(abs(x-y) < 0x7FFFFFFF / 30 for x, y in zip(gains, gains[1:]))

    # Keep the same virtual device muted long enough for the native fixed-point
    # smoothing to settle. Reopen the control; the effect state continues.
    sustained = [127] * 8 + [0] * 640 + [127] * 4
    tail = continuous_mix(sim, options, stock, A * len(sustained), B * len(sustained), sustained)
    assert tail.gains[647] == 0 and tail.post[647*8:648*8] == SILENCE
    assert any(tail.pre[647*8:648*8]) and any(tail.post[-8:])
    print(f"Continuous: {n} native four-frame blocks, pre-gain path and Tremolo phases identical "
          f"between Master schedules; next-frame ratio {next_ratio:.6f}; "
          f"after 256 frames gain {gains[71]/0x7FFFFFFF:.6f}; output/SPORT0 bit-identical.")
    print(f"Extended mute: same-instance {len(sustained)*4} frames, post-Master reached digital "
          "zero while the mix remained active; reopening the control restored output.")


def check(sim, options, stock):
    def render(a=A, b=B, route=3, master=127, swapped=False, phase=None):
        pre, post, tx0, tx1, gains = execute(sim, options, stock, a, b, route, master, swapped, tremolo_phase=phase)
        assert tx0[1::2] == post, "SPORT0 secondary differs from Master block"
        assert not any(tx0[::2] + tx1[::2]), "Master routine changed other transmit lanes"
        return pre, post, gains

    zero = render(SILENCE, SILENCE)
    only_a = render(A, SILENCE)
    only_b = render(SILENCE, B)
    both = render()
    assert zero[:2] == (SILENCE, SILENCE)
    for where in range(2):
        assert any(only_a[where]) and any(only_b[where])
        error = max(abs(x - y - z) for x, y, z in zip(both[where], only_a[where], only_b[where]))
        assert error < 64, f"two inputs differ from their sum by {error}"
    print("Both tagged inputs reach pre-Master, post-Master and SPORT0 TX.")
    # Route 1 processes A, route 2 processes B, route 3 processes the sum.
    for route, affected, unaffected in ((1, (A, SILENCE), (SILENCE, B)),
                                         (2, (SILENCE, B), (A, SILENCE))):
        dry = render(*affected, route=route)[0]
        fx = render(*affected, route=route, swapped=True)[0]
        assert fx[::2] == dry[1::2] and fx[1::2] == dry[::2]
        assert render(*unaffected, route=route)[0] == render(*unaffected, route=route, swapped=True)[0]
    dry = render(route=3)[0]
    fx = render(route=3, swapped=True)[0]
    assert fx[::2] == dry[1::2] and fx[1::2] == dry[::2]
    assert render(route=0)[0] == render(route=0, swapped=True)[0]
    print("Factory routes 0/1/2/3 place the tagged FX at neither output, input A, input B, and sum.")
    quiet = render(master=0)
    middle = render(master=64)
    assert quiet[0] == middle[0] == both[0]
    assert quiet[1] == SILENCE and quiet[2] == (0, 0)
    assert middle[2][0] == 0x1FFFFFFF and both[2][0] == 0x7FFFFFFF
    rms_ratio = (sum(x * x for x in middle[1]) / sum(x * x for x in both[1])) ** 0.5
    assert 0.248 < rms_ratio < 0.252
    print(f"Master 0 silences both channels; 64/127 recorded RMS ratio {rms_ratio:.6f}.")
    for route, affected, untouched in ((1, (A, SILENCE), (SILENCE, B)), (2, (SILENCE, B), (A, SILENCE))):
        dry = render(*affected, route=route)[1]
        wet = render(*affected, route=route, phase=0x10000000)[1]
        assert any(wet) and wet != dry
        assert render(*untouched, route=route, phase=0x10000000)[1] == render(*untouched, route=route)[1]
    ratios = []
    for phase in (0x10000000, 0xE0000000):
        bypass = render(route=0, phase=phase)[1]
        wet = render(route=3, phase=phase)[1]
        assert bypass == both[1] and any(wet) and wet != bypass
        assert render(route=3, master=0, phase=phase)[1] == SILENCE
        ratios.append((sum(x*x for x in wet) / sum(x*x for x in bypass)) ** 0.5)
    assert 0.70 < ratios[0] < 0.74 and 0.11 < ratios[1] < 0.14
    print("Factory St Tremolo: separates the two deck routes; combined post-Master RMS "
          f"ratios for two initial phases {ratios[0]:.6f}, {ratios[1]:.6f}; Master 0 silences both.")
    print("Boundary: synthetic deck buffers, initialized effect state and callback ABI adapter. "
          "The St Tremolo sample routine and four native helpers, mixer, Master and SPORT stores execute.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sim", help="GNU Blackfin simulator binary")
    parser.add_argument("--sim-option", action="append", default=[],
                        help="additional arguments to the virtual Blackfin simulator")
    parser.add_argument("--emit-elf", type=Path, help="emit one standalone dual-input sample fixture")
    args = parser.parse_args()
    image = DUMP.read_bytes()
    assert sha256(image).hexdigest() == DUMP_SHA
    stock = {start: extract_region(image, 2, start, length) for start, length in REGIONS}
    if args.emit_elf:
        args.emit_elf.write_bytes(fixture(stock, A, B, 3, 127, False))
    if args.sim:
        options = [*SIM_OPTIONS, *args.sim_option]
        check(args.sim, options, stock)
        check_continuous(args.sim, options, stock)
    if not args.sim and not args.emit_elf:
        parser.error("supply --sim or --emit-elf")
