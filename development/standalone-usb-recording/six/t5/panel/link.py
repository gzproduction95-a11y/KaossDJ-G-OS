"""Compile the panel extension and splice its guarded native Thumb entries."""
from pathlib import Path
from struct import iter_unpack, pack, pack_into, unpack_from
from subprocess import run
from tempfile import TemporaryDirectory

from check_recording import assemble
from firmware_layout import APP_ADDRESS, thumb_branch
from inspect_spi_dump import factory_word_sum

HERE = Path(__file__).resolve().parent
EVENT_GUARD = 0xef30
PACKET_GUARD = 0xfaf0
CODE = 0x20004370
STATE = 0x200049c0
READY = 0x200049f0
PACKET_SITES = (0x6428, 0x65e4, 0x5d7a, 0x7532)
OLD_EVENT_POINTER = 0xea58


def compile_panel(t4_event, state):
    assert t4_event & 1 and state % 4 == 0
    with TemporaryDirectory() as temp:
        obj = Path(temp) / "panel.o"
        run(["clang", "--target=armv7em-none-eabi", "-mthumb", "-mcpu=cortex-m4",
             "-Oz", "-ffreestanding", "-fno-builtin", "-fno-jump-tables",
             "-fno-stack-protector", "-fomit-frame-pointer", "-Wall", "-Wextra",
             "-Werror", f"-DPANEL_STATE={state:#x}", f"-DT4_PANEL_EVENT={t4_event:#x}",
             "-c", str(HERE / "panel.c"), "-o", str(obj)], check=True)
        elf = obj.read_bytes()
    assert elf[:7] == b"\x7fELF\x01\x01\x01" and unpack_from("<H", elf, 18)[0] == 40
    offset, = unpack_from("<I", elf, 32)
    stride, count, strings = unpack_from("<3H", elf, 46)
    sections = [unpack_from("<10I", elf, offset + stride * j) for j in range(count)]

    def content(section):
        pos, size = sections[section][4:6]
        return elf[pos:pos + size]

    def name(table, pos):
        return table[pos:table.index(0, pos)].decode()

    names = {name(content(strings), item[0]): j for j, item in enumerate(sections)}
    text = names[".text"]
    assert not any(row[1] in (4, 9) and row[7] == text for row in sections)
    assert ".rodata" not in names and ".data" not in names and ".bss" not in names
    symbols = names[".symtab"]
    symbols_text = content(sections[symbols][6])
    entries = {}
    for pos, address, size, flags, _, section in iter_unpack("<IIIBBH", content(symbols)):
        if section == text and flags == 0x12:
            assert size and address & 1
            entries[name(symbols_text, pos)] = address
    assert set(entries) == {"panel_event", "panel_packet"}
    code = content(text)
    return code + bytes(-len(code) % 4), entries


def edit_vsb(vsb, t4_event, panel_event, panel_packet, ready):
    patched = bytearray(vsb)

    def put(address, original, value):
        offset = address - APP_ADDRESS + 256
        assert len(value) == len(original)
        assert patched[offset:offset + len(original)] == original, (hex(address), patched[offset:offset + len(original)].hex())
        patched[offset:offset + len(value)] = value

    for address, args, size in (
        (EVENT_GUARD, {"PANEL_EVENT": panel_event, "T4_PANEL_EVENT": t4_event}, 28),
        (PACKET_GUARD, {"PANEL_PACKET": panel_packet}, 36),
    ):
        args.update(GUARD=address, PANEL_READY=ready)
        guard = assemble(HERE / "guard.S", tuple(f"{k}={v:#x}" for k, v in args.items()))
        assert len(guard) == size
        put(address, bytes(len(guard)), guard)
    put(OLD_EVENT_POINTER, pack("<I", t4_event), pack("<I", EVENT_GUARD | 1))
    for address in PACKET_SITES:
        put(address, thumb_branch(address, 0xc7a2, link=True),
            thumb_branch(address, PACKET_GUARD, link=True))
    pack_into("<H", patched, 270, 0)
    pack_into("<H", patched, 270, -factory_word_sum(patched[256:]) & 65535)
    return bytes(patched)


def relocate(vsb, t4_event, code_address, state, ready):
    """Returns patched VSB and position-linked ARM text for the boot loader."""
    code, entries = compile_panel(t4_event, state)
    return edit_vsb(vsb, t4_event, code_address + entries["panel_event"],
                    code_address + entries["panel_packet"], ready), code


def boot_image(vsb, t4_event):
    """The checked SPI overlay covers the panel code and its zeroed state."""
    vsb, code = relocate(vsb, t4_event, CODE, STATE, READY)
    assert CODE + len(code) <= STATE and STATE + 48 == READY and READY + 4 <= 0x20004a00
    return vsb, code.ljust(READY - CODE, b"\0")
