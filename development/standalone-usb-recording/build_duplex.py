"""Build the KAOSS DJ R10.3 Standalone USB duplex release."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from struct import iter_unpack, pack, pack_into, unpack_from
from subprocess import run
from tempfile import TemporaryDirectory

from build_master_combined import service_layout
from build_provision_diagnostic import GLUE, build_provision_diagnostic
from build_r9 import BIN, OUT, VSB
from capture_profile import duplex_configuration
from check_dsp_mix import DUMP
from check_master_resident_startup import AUTO_DELAY, ROOT, STOCK, SUPERVISED_BASE, linked_resident_stage, read_boot
from check_master_stage_loader import add_stage
from check_recording import assemble
from dsp_duplex_layout import add_duplex_selector
from firmware_layout import APP_ADDRESS, USB_CODE, USB_PROFILE, thumb_branch
from r9_install import APP_SHA, SPI_SHA, checked


HERE = Path(__file__).resolve().parent
GUARD_BASE = USB_PROFILE - 0x20
STACK_FLOOR = 0x20005800
RELEASE_VSB = "KaossDJ_1.06_KDP8_R10.3_USB_Duplex.vsb"
RELEASE_BIN = "KDP8_R10.3_DSP.bin"


def compile_runtime(build, source='duplex_mcu.c'):
    obj = build / 'duplex-runtime.o'
    run(['clang', '--target=armv7em-none-eabi', '-mthumb', '-mcpu=cortex-m4', '-Oz',
         '-ffreestanding', '-fno-builtin', '-fno-jump-tables', '-fno-stack-protector',
         *(['-fomit-frame-pointer'] if source!='duplex_mcu.c' else []), '-Wall', '-Wextra', '-Werror', '-c', str(HERE / source), '-o', str(obj)], check=True)
    elf = obj.read_bytes()
    assert elf[:7] == b'\x7fELF\x01\x01\x01' and unpack_from('<H', elf, 18)[0] == 40
    offset, = unpack_from('<I', elf, 32)
    stride, count, strings = unpack_from('<3H', elf, 46)
    sections = [unpack_from('<10I', elf, offset + index*stride) for index in range(count)]

    def section_data(index):
        start, length = sections[index][4:6]
        return elf[start:start+length]

    def name(strings, offset):
        return strings[offset:strings.index(0, offset)].decode()

    names = {name(section_data(strings), row[0]): i for i, row in enumerate(sections)}
    executable = names['.text']
    code = bytearray(section_data(executable))
    table = names['.symtab']
    symbols = list(iter_unpack('<IIIBBH', section_data(table)))
    symbol_strings = section_data(sections[table][6])
    entries = {name(symbol_strings, loc): value for loc, value, _, bits, _, section in symbols
               if bits & 15 == 2 and section == executable and loc}
    for site, ref in iter_unpack('<II', section_data(names['.rel.text'])):
        kind = ref & 255
        _, target, _, bits, _, section = symbols[ref >> 8]
        assert section == executable and bits & 15 == 2 and target & 1
        assert kind in (10, 30) and code[site:site+4] == thumb_branch(site, site, link=kind == 10)
        code[site:site+4] = thumb_branch(site, target & ~1, link=kind == 10)
    assert len(code) % 4 == 0 and '.rodata' not in names and '.data' not in names
    return code, entries


def link_mcu_stage(stock, build, *, source='duplex_mcu.c', configuration=duplex_configuration, stack_floor=STACK_FLOOR):
    base, functions = linked_resident_stage(AUTO_DELAY, abort_ready=True, duplex=True)
    runtime, entries = compile_runtime(build, source)
    runtime_address = SUPERVISED_BASE + len(base)
    runtime_entries = {name: runtime_address + offset for name, offset in entries.items()}
    veneers_address = runtime_address + len(runtime)
    args = {
        'DO_SETUP': runtime_entries['duplex_route_setup'],
        'DO_MIDI': runtime_entries['duplex_midi_byte'],
        'DO_ALT': runtime_entries['duplex_get_alt'],
        'DO_LOCAL': runtime_entries['duplex_local'],
        'NATIVE_LOCAL': functions['master_session_audio.S'] | 1,
    }
    veneers = assemble('duplex_stage.S', tuple(f'{name}={value:#x}' for name, value in args.items()))
    descriptor_address = veneers_address + len(veneers)
    profile = configuration(stock)
    stage = bytearray(base + runtime + veneers + profile)
    stage += bytes(-len(stage) % 4)
    for placeholder, destination in ((0x11112223, veneers_address+0x55),
                                     (0x11112225, runtime_entries['duplex_service'])):
        needle = pack('<I', placeholder)
        assert stage.count(needle) == 1
        pack_into('<I', stage, stage.index(needle), destination)
    assert SUPERVISED_BASE+len(stage) <= stack_floor, hex(SUPERVISED_BASE+len(stage))
    guards = {'GUARD_BASE': GUARD_BASE, 'SETUP_ENTRY': veneers_address | 1,
              'MIDI_ENTRY': veneers_address+0x25, 'ALT_ENTRY': veneers_address+0x31,
              'FEEDBACK_ENTRY': runtime_entries['duplex_feedback'], 'DESCRIPTOR': descriptor_address}
    return (bytes(stage), functions), guards, runtime_entries


def build(asm, build_directory, *, linker=link_mcu_stage):
    r9 = checked(OUT/VSB, APP_SHA)
    prior_dsp = checked(OUT/BIN, SPI_SHA)
    stock = STOCK.read_bytes()[256:]
    factory = DUMP.read_bytes()
    ipl = read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')

    prepared, guards, entries = linker(stock, build_directory)
    layout = service_layout(stock, ipl, GLUE+8, abort_ready=True, prepared=prepared)
    stage = layout[1]
    dsp, _, regions = add_duplex_selector(prior_dsp, asm)
    staged = 0x80000
    erased = dsp[:staged] + factory[staged:staged+4096] + dsp[staged+4096:]
    target = add_stage(erased, stage)
    glue_code = assemble('duplex_guards.S', tuple(f'{name}={value:#x}' for name, value in guards.items()))
    glue_end = GUARD_BASE + len(glue_code)
    assert glue_end < 0xeb58
    base, _, free = build_provision_diagnostic(factory, target, ipl, autocal=True,
                                               resident=layout, service_screen=True, probe=True, duplex=True,
                                               spare=((glue_end, 0xeb58),))
    app = bytearray(base[256:])

    def replace(where, before, after):
        index = where-APP_ADDRESS
        assert len(before) == len(after) and app[index:index+len(before)] == before, hex(where)
        app[index:index+len(after)] = after

    assert len(free) == 1
    lo, hi = free[0]
    monitor = (lo+3) & ~3
    observer = assemble('master_monitor.S', ('R6_RAW_PAGES', 'R7_FLASH_SIGNATURE', 'R8_COMPACT_PAGES',
                                            'R9_PROBE_PAGES', 'DUPLEX_AUDIO_PAGES', f'MONITOR_ADDRESS={monitor:#x}'))
    assert monitor+len(observer) <= hi
    # The conventional monitor still handles the R9 queries. Only its tail
    # USB dispatch entry changes for normal Standalone.
    dispatch = pack('<I', USB_CODE | 1)
    if dispatch in observer:
        assert observer.count(dispatch) == 1
        observer = observer.replace(dispatch, pack('<I', GUARD_BASE | 1))
    else:
        # The tail itself forwards to the original integration handler.
        assert b'KDR9' in observer
    app[monitor-APP_ADDRESS:monitor-APP_ADDRESS+len(observer)] = observer
    start = GLUE-APP_ADDRESS
    assert app[start:start+168].count(dispatch) == 1
    place = app.index(dispatch, start, start+168)
    pack_into('<I', app, place, monitor | 1)

    # The monitor's stock fallback is a relative jump. Rebuild just that
    # tail target, leaving its vendor and Controller checks identical.
    span = app[monitor-APP_ADDRESS:monitor-APP_ADDRESS+len(observer)]
    if pack('<I', GUARD_BASE | 1) not in span:
        matches = [monitor+i for i in range(0,len(span)-3,2)
                   if span[i:i+4] == thumb_branch(monitor+i, USB_CODE)]
        assert len(matches) == 1, matches
        replace(matches[0], thumb_branch(matches[0], USB_CODE), thumb_branch(matches[0], GUARD_BASE))

    # Storage mode has its own descriptor and never reaches this branch.
    config_entry = USB_CODE+0x80
    replace(config_entry, app[config_entry-APP_ADDRESS:config_entry-APP_ADDRESS+4],
            thumb_branch(config_entry, GUARD_BASE+0x44))
    for site, original, offset in ((0xb9a8,0xb6b8,0x10),(0x9040,0xc394,0x20),(0x90ba,0xc394,0x20)):
        replace(site, thumb_branch(site, original, link=True), thumb_branch(site, GUARD_BASE+offset, link=True))
    replace(0x8aae, thumb_branch(0x8aae, 0xbddc, link=True),
            thumb_branch(0x8aae, USB_CODE, link=True))
    replace(0x8ab6, thumb_branch(0x8ab6, 0xc140, link=True),
            thumb_branch(0x8ab6, USB_CODE+0x1c, link=True))
    # Both modes now route setup through GUARD_BASE. Reuse the old setup
    # handler before its independent capture-DMA entry.
    receive = assemble('duplex_guards.S', ('DUPLEX_RX_GUARD', f'RX_GUARD_ADDRESS={USB_CODE:#x}'))
    # Keep the unused gap identical to R10.2 and replace only the IN guard.
    assert len(receive) == 0x7c and receive[0x78:] == pack('<I', 0x20002b28)
    assert receive[0x2c:0x68] == bytes(0x68-0x2c)
    offset = USB_CODE - APP_ADDRESS
    app[offset:offset+0x2c] = receive[:0x2c]
    replace(USB_CODE+0x68, bytes.fromhex('1e480078000701d4dff804f0dff804f05fcf0000'), receive[0x68:])
    replace(0xaae6, thumb_branch(0xaae6, USB_CODE+0x9c), thumb_branch(0xaae6, GUARD_BASE+0x30))
    app[GUARD_BASE-APP_ADDRESS:glue_end-APP_ADDRESS] = glue_code
    pack_into('<H', app, 14, 0)
    pack_into('<H', app, 14, -sum(n for n, in iter_unpack('<H', app)) & 65535)
    assert app[0x7800:0x7c00] == r9[256+0x7800:256+0x7c00] == stock[0x7800:0x7c00]
    return r9[:256]+app, target, stage, ipl, regions, entries


if __name__ == '__main__':
    from check_dsp_trace_observer import assemble as blackfin_assemble

    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--assembler', required=True)
    parser.add_argument('--objcopy', required=True)
    parser.add_argument('--export-dir', type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as temporary:
        folder = Path(temporary)
        vsb, target, stage, *_ = build(
            lambda code: blackfin_assemble(code, args.assembler, args.objcopy, folder), folder)
    print(f'R10.3 MCU stage: {len(stage)} bytes')
    for name, image in ((RELEASE_VSB, vsb), (RELEASE_BIN, target)):
        print(f'{sha256(image).hexdigest()}  {name}')
        if args.export_dir is not None:
            with (args.export_dir / name).open('xb') as file:
                file.write(image)
