"""Read saved images only. No device access, installation or firmware output."""
import argparse
import csv
import struct
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "standalone-usb-recording"))
import check_dsp_mix as dsp
from extract_dsp_region import extract_region

BASE, INDEX, MODULES = 0xAE0B5E, 0xAFEB60, 0xAD6948
COUNT, SIZE, FIRST, STRIDE = 120, 1024, 0x28E, 74


def ptr(mem, address):
    return struct.unpack_from("<I", mem, address)[0]


def label(mem, address):
    return mem[address:mem.index(0, address, address + 100)].decode("ascii").strip()


def images():
    stock = dsp.DUMP.read_bytes()
    assert dsp.sha256(stock).hexdigest() == dsp.DUMP_SHA
    mem = bytearray(0xEA1754)
    for off, end in [(4, 0x2004), (0xAD6058, 0xB27150), (0xE80000, len(mem))]:
        mem[off:end] = extract_region(stock, 2, off, end - off)
    assert struct.unpack_from("<H", mem, BASE - 2)[0] == COUNT
    for version in ("R8", "R10", "R10.1"):
        path = ROOT / "固件交付" / f"KDP8-{version}" / f"KDP8_{version}_DSP.bin"
        image = path.read_bytes()
        for off, length in [(BASE - 2, 2 + COUNT * SIZE), (INDEX, COUNT * 4),
                            (0xAD6058, 44 * 52 + 45 * 4), (0xE80A24, 0x320)]:
            assert extract_region(image, 2, off, length) == mem[off:off + length], (version, hex(off))
    return mem


def inventory(mem):
    entries = [ptr(mem, MODULES + i * 4) for i in range(45)]
    assert sorted(entries[:44]) == list(range(0xAD6058, MODULES, 52))
    assert entries[44] == entries[0]
    modules = [label(mem, ptr(mem, d)) for d in entries[:44]]
    records, params, users = [], [], defaultdict(set)
    for num in range(1, COUNT + 1):
        addr = ptr(mem, INDEX + (num - 1) * 4)
        assert addr == BASE + SIZE * (num - 1)
        name = label(mem, addr + 1)
        assert 0 < len(name) <= 16 and name.isprintable()
        ids = []
        for slot in range(5):
            start = addr + FIRST + slot * STRIDE
            mid = mem[start]
            desc = entries[mid]
            ids.append(mid)
            users[mid].add(num)
            if mid == 1:  # NoFx(mute) is retained in the inventory, omitted in the parameter export.
                continue
            table = ptr(mem, desc + 0x14)
            assert mem[start + 3] & 0x40 and table and 0 < mem[desc + 4] <= 32
            for i in range(mem[desc + 4]):
                meta = ptr(mem, table + 4 * i)
                field = label(mem, ptr(mem, meta))
                pos = start + 10 + i * 2
                value = struct.unpack_from("<H", mem, pos)[0]
                assert field.isprintable() and field and value % 256 == 0
                params.append((num, name, slot + 1, mid, modules[mid], i, field,
                               f"0x{pos:08X}", f"0x{value:04X}", value // 256))
        records.append((num, name, addr, ids))
    assert len({r[1] for r in records}) == COUNT
    assert len(users) == 34 and len(params) == 5626
    return records, entries, modules, users, params


def simulate(mem, records, entries, sim):
    # Run the original ADCA38 slot lookup. Model each active preset at context + 12.
    code = bytearray(dsp.constant(14, dsp.STACK - 64))
    output, copy = 0x40000, 0x50000
    expected = []

    def lookup(addr, ids):
        code.extend(dsp.constant(0, addr - 12) + dsp.constant(9, 0xE93870) + dsp.halfwords(0x9308))
        for s, mid in enumerate(ids):
            code.extend(dsp.call(0xADCA38, s))
            code.extend(dsp.constant(9, output + 4 * len(expected)) + dsp.halfwords(0x9308))
            expected.append(entries[mid])

    for _, _, addr, ids in records:
        lookup(addr, ids)
    _, _, orig, ids = records[41]  # 42 Slicer
    donor = records[43][2]  # 44 LPF Slicer
    test = mem[orig:orig + SIZE]
    pos = FIRST + 2 * STRIDE
    assert ids == [1, 23, 1, 1, 1] and mem[donor + pos] == 9
    test[pos:pos + STRIDE] = mem[donor + pos:donor + pos + STRIDE]
    lookup(copy, [1, 23, 9, 1, 1])
    lookup(orig, ids)
    size = 4 * len(expected)
    code += dsp.readout([(output, size)]) + dsp.halfwords(0x6000, dsp.HALT)
    assert dsp.ENTRY + len(code) < dsp.STACK - 64
    elf = dsp.make_elf([(".test", dsp.ENTRY, code), (".result", output, bytes(size)),
                        (".copy", copy, test), (".context", 0xE93870, bytes(16) + struct.pack("<I", MODULES)),
                        (".lookup", 0xADCA38, mem[0xADCA38:0xADCA68]),
                        (".modules", MODULES, mem[MODULES:MODULES + 180]),
                        (".presets", BASE, mem[BASE:BASE + COUNT * SIZE])])
    out = dsp.run_elf(sim, dsp.SIM_OPTIONS, elf, size)
    assert struct.unpack(f"<{len(expected)}I", out) == tuple(expected)
    print("ADCA38 verified 600/600 lookups, 5/5 modified copy and 5/5 untouched original.")


def parameter_tests(mem, sim):
    """Exercise two original parameter callbacks, isolated from the touch controller."""
    def parameter(num, slot, mid, index, field):
        start = ptr(mem, INDEX + 4 * (num - 1)) + FIRST + STRIDE * (slot - 1)
        assert mem[start] == mid
        desc = ptr(mem, MODULES + 4 * mid)
        meta = ptr(mem, ptr(mem, desc + 20) + 4 * index)
        assert label(mem, ptr(mem, meta)) == field
        return ptr(mem, meta + 12), mem[start + 10:start + STRIDE]

    def result(low, program, regions, fields):
        program += dsp.readout(fields) + dsp.halfwords(0x6000, dsp.HALT)
        assert len(program) < 0x7000
        low[:len(program)] = program
        elf = dsp.make_elf([(".harness", dsp.ENTRY, low)] +
                           [(f".r{a:x}", a, d) for a, d in regions.items()])
        total = sum(size for _, size in fields)
        return struct.unpack(f"<{total // 4}i", dsp.run_elf(sim, dsp.SIM_OPTIONS, elf, total))

    # The mixer fixture seeds phase and state, and calls the factory sample processor
    # via an adapter. Only the tested parameter is applied via the preset's callback.
    stock = dsp.DUMP.read_bytes()
    regions = {a: extract_region(stock, 2, a, n) for a, n in dsp.REGIONS}
    setter, values = parameter(42, 2, 23, 0, "./Dry:Wet")
    assert setter == 0xB10A3A and values[:2] == b"\x00\x64"
    renders = []
    for value in [100, 50, 0, 100]:
        low, prog, parts = dsp.initialize(regions, dsp.A, dsp.B, 3, 127, False, 0x10000000)
        for a, end in [(setter, 0xB10A56), (0xAD8CB8, 0xAD8DA0), (0xAD6DAE, 0xAD6E0E)]:
            parts[a] = mem[a:end]
        low[0x7700:0x7740] = values
        struct.pack_into("<H", low, 0x7700, value * 256)
        prog += dsp.constant(1, 0x27700) + dsp.constant(2, 0) + dsp.call(setter, 0x27100)
        prog += dsp.call(0xE9E3FC, dsp.OBJECT)
        renders.append(result(low, prog, parts, [(0xFF900040, 32), (0x27410, 8)]))
    assert len({row[:8] for row in renders}) == 3 and renders[0] == renders[-1]
    assert renders[0][-1] == renders[2][-2] == 0 and renders[0][-2] == renders[2][-1] > 0
    print("42 St Tremolo, Dry:Wet 100/50/0/100, first stereo frame:", [x[:2] for x in renders])

    # TapeEcho feedback test ends at the two coefficient words, before audio processing.
    setter, values = parameter(52, 2, 35, 11, ". Feedback")
    assert setter == 0xB138A4 and values[22:24] == b"\x00\x45"
    parts = {setter: mem[setter:0xB138D4], 0xAD6B9A: mem[0xAD6B9A:0xAD6BB4]}
    pairs = []
    for value in [69, 48, 0, 69]:
        low = bytearray(dsp.STACK - dsp.ENTRY)
        struct.pack_into("<I", low, 0x7108, 0x27400)
        low[0x7700:0x7740] = values
        struct.pack_into("<H", low, 0x7700 + 22, value * 256)
        prog = bytearray(dsp.constant(14, dsp.STACK - 64))
        prog += dsp.constant(1, 0x27700) + dsp.constant(2, 0) + dsp.call(setter, 0x27100)
        pairs.append(result(low, prog, parts, [(0x27440, 8)]))
    assert all(a == b for a, b in pairs) and pairs[0] == pairs[-1]
    assert pairs[0][0] > pairs[1][0] > pairs[2][0] == 0
    print("52 TapeEcho, feedback 69/48/0/69, coefficient pairs:", pairs)


def export(data, directory):
    records, entries, modules, users, params = data
    directory.mkdir(exist_ok=True, parents=True)
    lines = ["# KAOSS DJ 原厂 120 个程序与模块", "",
             "据这台机器的原厂 SPI 备份提取。原厂、R8、R10 和 R10.1 的程序记录及索引逐字节一致。",
             "编号用十进制。五列为存储槽位，不能据此推断音频串并联关系。横线代表 ID 1 的 NoFx(mute)。",
             "地址为 Blackfin 第二阶段加载地址。参见[验证说明](验证说明.md)和[参数明细](原厂参数明细.csv)。", "",
             "| 程序 | 原厂名称 | 槽 1 | 槽 2 | 槽 3 | 槽 4 | 槽 5 | DSP 地址 |",
             "|---:|---|---|---|---|---|---|---|"]
    for num, name, addr, ids in records:
        slots = " | ".join("—" if m == 1 else modules[m].strip("<>") for m in ids)
        lines.append(f"| {num:02} | {name} | {slots} | `{addr:08X}` |")
    lines += ["", "## 按模块查程序", "", "模块名保留固件拼写。未引用仅表示此处的 120 个程序没有选用该 ID。",
              "ID 44 再次指向 ID 0。表中的模块包含直通、静音、振荡器和共用处理函数的条目。", "",
              "| ID | 内部名 | 描述符 | 引用程序数 | 程序编号 |", "|---:|---|---|---:|---|"]
    for mid, name in enumerate(modules):
        numbers = sorted(users.get(mid, ()))
        listing = "、".join(map(str, numbers)) or "未引用"
        lines.append(f"| {mid} | `{name}` | `{entries[mid]:08X}` | {len(numbers)} | {listing} |")
    (directory / "原厂程序与模块.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    with (directory / "原厂参数明细.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["程序编号", "程序名", "槽位", "模块ID", "模块名", "参数索引从0起", "参数原名",
                         "DSP地址", "原始16位字", "原始字除以256（未换算单位）"])
        writer.writerows(params)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so all validation checks are enabled.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sim", type=Path, help="optional Blackfin simulator")
    parser.add_argument("--export", type=Path, help="output directory for Markdown and CSV")
    args = parser.parse_args()
    memory = images()
    data = inventory(memory)
    print("120 unique records, 44 descriptors, 33 referenced IDs excluding mute, 5626 parameter rows.")
    if args.sim:
        simulate(memory, data[0], data[1], args.sim)
        parameter_tests(memory, args.sim)
    if args.export:
        export(data, args.export)
