"""Standalone FX dispatch for native and second-resident five-slot graphs."""

from dataclasses import dataclass

from extract_dsp_region import extract_region

DATA = 0xFF800000
WORK = 0xFF900000
SHADOW_DATA = 0xCC0000
SHADOW_WORK = 0xCC4000
MODE = 0xCC9014
BASE = 0xCC9800
LIMIT = 0xCCB000
MIX = 0xFFA03276
ROUTES = (0xE9E4DA, 0xE9E51A, 0xE9E586, 0xE9E618)
BYPASS_PRIMARY = 1
ENGAGE_SHADOW = 2
SHADOW_FIRST = 4
FREEZE_PRIMARY = 8

LEGACY_T4_SITES = {
    0xADEE8C: 8,     # factory program loader entry
    0xADF1CC: 10,    # factory program loader exit
    0xADE9C4: 4,     # stock clearing base
    0xADE9D8: 8,     # stock clearing extent
    0xADEA46: 4,     # stock history slot lookup
    0xE9D6E0: 4,     # native FX Depth entry
}


@dataclass(frozen=True)
class Layout:
    payload: bytes
    dispatch: int
    prune_shadow: int


def load(reg, value):
    return f"{reg}.L={value & 0xFFFF}; {reg}.H={(value >> 16) & 0xFFFF};"


def copy_stereo(source, target):
    return f"""
{load('P0', source)}
{load('P1', target)}
R0=[P0]; R1=[P0+4];
[P1]=R0; [P1+4]=R1;
"""


def invoke(data, work, graph=MIX):
    return f"""
{load('R0', data + 0x720)}
{load('R1', work + 0xE8)}
{load('P1', graph)}
CALL (P1);
"""


def dispatch_source(mode=MODE, primary_graph=MIX, shadow_graph=MIX, legacy_graph=MIX):
    return f"""
.text
{load('P0', mode)}
R2=[P0];
CC=R2==0;
IF CC JUMP legacy;
CC=BITTST(R2,3);
IF CC JUMP loading;
CC=BITTST(R2,1);
IF CC JUMP shadow;
CC=BITTST(R2,0);
IF CC JUMP dry;
{load('P1', primary_graph)}
JUMP (P1);
legacy:
{load('P1', legacy_graph)}
JUMP (P1);
dry:
LINK 12;
{load('P1', primary_graph)}
CALL (P1);
UNLINK;
dry_now:
{copy_stereo(DATA + 0x908, DATA + 0x918)}
RTS;
loading:
CC=BITTST(R2,1);
IF !CC JUMP dry_now;
LINK 12;
JUMP.S apply_shadow_only;
shadow:
LINK 12;
CC=BITTST(R2,0);
IF CC JUMP shadow_only;
CC=BITTST(R2,2);
IF CC JUMP shadow_before_primary;
{load('P1', primary_graph)}
CALL (P1);
{copy_stereo(DATA + 0x918, SHADOW_DATA + 0x908)}
CALL shadow_audio;
{copy_stereo(SHADOW_DATA + 0x918, DATA + 0x918)}
JUMP done;
shadow_before_primary:
{copy_stereo(DATA + 0x908, SHADOW_DATA + 0x908)}
CALL shadow_audio;
{copy_stereo(SHADOW_DATA + 0x918, DATA + 0x908)}
{invoke(DATA, WORK, primary_graph)}
JUMP done;
shadow_only:
{load('P1', primary_graph)}
CALL (P1);
apply_shadow_only:
{copy_stereo(DATA + 0x908, SHADOW_DATA + 0x908)}
CALL shadow_audio;
{copy_stereo(SHADOW_DATA + 0x918, DATA + 0x918)}
done:
UNLINK;
RTS;
shadow_audio:
{load('R0', SHADOW_DATA + 0x720)}
{load('R1', SHADOW_WORK + 0xE8)}
{load('P1', shadow_graph)}
JUMP (P1);
"""


def prune_shadow_source():
    # The separated graph still uses its FX Release tail. It has no two
    # physical deck tails and no placeholder sink entries to process.
    code = ['.text']
    for address, config in ((0x3C0, 0x10005), (0x570, 0x10007)):
        code += [load('P0', SHADOW_DATA + address),
                 load('R0', SHADOW_DATA + address + 8 * 12),
                 '[P0+12]=R0;', load('R0', config), '[P0+140]=R0;']
    return '\n'.join((*code, 'SSYNC;', 'RTS;', ''))


def asm(source):
    # The historical simulator harness also loads private test fixtures.
    # Import it only for tests that use its assembler.
    from side import asm as assemble
    return assemble(source)


def layout(base=BASE, *, mode=MODE, primary_graph=MIX, shadow_graph=MIX, legacy_graph=MIX):
    dispatch = asm(dispatch_source(mode, primary_graph, shadow_graph, legacy_graph))
    prune = base + (len(dispatch) + 3) // 4 * 4
    code = dispatch.ljust(prune - base, b'\0') + asm(prune_shadow_source())
    if base == BASE:
        assert base + len(code) <= LIMIT
    return Layout(code, base, prune)


def route_patch(dispatch):
    return asm('.text\n' + load('P1', dispatch) + '\n')


def patch_routes(raw, dispatch, *, factory, previous=MIX):
    """Install a dispatcher in the four native Standalone FX route call sites."""
    from side import replace
    native = route_patch(MIX)
    replacement = route_patch(dispatch)
    assert len(native) == len(replacement) == 8
    for address in ROUTES:
        assert extract_region(factory, 2, address, 8) == native
        replace(raw, address, route_patch(previous), replacement)


def revert_t4_fx(raw, factory, *, old_entries):
    """Remove the verified T4 latch hooks before patching the T5 dispatch."""
    from side import call, direct_jump, replace

    expected = {
        0xADEE8C: direct_jump(0xADEE8C, old_entries[10]).ljust(8, b'\0'),
        0xADF1CC: direct_jump(0xADF1CC, old_entries[11]).ljust(10, b'\0'),
        0xADE9C4: call(0xADE9C4, old_entries[12]),
        0xADE9D8: direct_jump(0xADE9D8, old_entries[13]).ljust(8, b'\0'),
        0xADEA46: call(0xADEA46, old_entries[12]),
        0xE9D6E0: call(0xE9D6E0, old_entries[15]),
    }
    for address, size in LEGACY_T4_SITES.items():
        replace(raw, address, expected[address], extract_region(factory, 2, address, size))
    for address in ROUTES:
        replace(raw, address, route_patch(old_entries[14]), route_patch(MIX))
