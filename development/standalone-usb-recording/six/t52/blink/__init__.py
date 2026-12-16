"""Add a Standalone assignment confirmation to the exact T5.1 display path."""
from pathlib import Path
from struct import pack, pack_into, unpack_from

from check_recording import assemble
from firmware_layout import thumb_branch
from inspect_spi_dump import factory_word_sum
from storage import service

HERE = Path(__file__).resolve().parent
BASE = 0xF1F4
REFRESH = 0xE328
TICK_HOOK = 0xC06A
TICK_WRAPPER = 0xEB44
SLOTS = (
    (REFRESH, bytes.fromhex("8d000047e91863438acb5e7640dc260c9a3c53ba")),
    (0xE340, bytes.fromhex("e17f9196f6b0fd3efe193d7da76922cb")),
    (0xE354, bytes.fromhex("7d0750895bdf546365e5488d53e820e9")),
    (TICK_WRAPPER, bytes.fromhex("51b761853f111a595905e5dd367df9ea9cebfd73")),
    (BASE, bytes.fromhex(
        "53aa02357faa577030eef6397fe747c9"
        "96c2ca4c12d3d8200a6754f112131a1c"
        "1f556f7074787f80"
    )),
)

def panel_source(source):
    """Add a timed Standalone poll and restore the display on chord release."""
    def edit(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError("Unexpected assignment path")
        source = source.replace(old, new)

    # Separate the program-change handler to keep the linked panel in its RAM
    # window. This leaves the existing selection and voice logic intact.
    edit("static void select_program(unsigned program)",
         "static __attribute__((noinline)) void select_program(unsigned program)")
    edit("static void target(unsigned side, unsigned source, unsigned index, bool down)",
         f"""static __attribute__((noinline)) void end_assignment(unsigned side)
{{
    panel->assign.source[side] = 0;
    if (U8(0x200028dc) == 8 + side) {{
        U8(0x200028dc) = 0;
        ((void (*)(void))0x601d)();
    }}
}}

static void poll_assignment(void)
{{
    if (U8(0x20000e70) || U32(0x20004a40) != 1)
        return;
    if ((unsigned)U8(0x200028dc) - 8 < 2 && !U32(0x200028e0))
        *(volatile uint16_t *)0x200028f2 = 0;  /* Third flash ended lit. */
    unsigned shifted = U32(0x20001ba4) >> 1;
    for (unsigned side = 0; side < 2; ++side, shifted >>= 25) {{
        struct Assignment *pending = &panel->assign;
        uint8_t source = pending->source[side];
        if ((shifted & 1) && source && source < 128 &&
            TICKS - pending->tick[side] >= ASSIGN_TICKS) {{
            unsigned program = PROGRAM;
            pending->source[side] = source | 128;
            if (program < INPUT_FX) {{
                panel->programs[pending->index[side]] = program + 1;
                ((void (*)(unsigned)){BASE | 1:#x})(side);
            }}
        }}
    }}
}}

static void target(unsigned side, unsigned source, unsigned index, bool down)""")
    edit("""        if (pending->source[side] == source) {
            if (shifted && TICKS - pending->tick[side] >= ASSIGN_TICKS && PROGRAM < INPUT_FX)
                panel->programs[pending->index[side]] = PROGRAM + 1;
            pending->source[side] = 0;
        }""",
         """        if ((pending->source[side] & 127) == source)
            end_assignment(side);""")
    edit("        panel->assign.source[key == 0x6e] = 0;", "        end_assignment(key == 0x6e);")
    edit("void panel_event(uint32_t event)\n{", """void panel_event(uint32_t event)
{
    if (event == (UINT32_MAX & ~255u)) {
        poll_assignment();
        return;
    }""")
    return source

def patch(vsb):
    """Install the held assignment timer with the native periodic display call."""
    if vsb[service._ix(0xef40):service._ix(0xef44)] != pack("<I", 0x200049f0):
        raise ValueError("Unexpected panel readiness literal")
    code = assemble(HERE / "blink.S")
    out = bytearray(vsb)
    directory = [unpack_from("<3H", vsb, service._ix(service.DIRECTORY) + i * 6)
                 for i in range(len(service.SLOTS))]
    cursor = 0
    for start, old in SLOTS:
        end = start + len(old)
        full = slice(service._ix(start), service._ix(end))
        if vsb[full] != old:
            raise ValueError(f"Unexpected assignment flash slot {start:#x}")
        if any(n and src < end and src + n > start for src, _, n in directory):
            raise ValueError("Assignment confirmation overlaps maintenance source data")
        part = code[start - REFRESH:end - REFRESH]
        if any(code[cursor:start - REFRESH]) or not part:
            raise ValueError("Assignment confirmation code does not fit the allowed slots")
        out[full.start:full.start + len(part)] = part
        cursor = end - REFRESH
    if len(code) > cursor:
        raise ValueError("Assignment confirmation code exceeds the allowed slots")
    for site in (0x60b2, 0x6d3e):
        off = service._ix(site)
        if vsb[off:off + 4] != thumb_branch(site, 0xa566, link=True):
            raise ValueError(f"Unexpected native preset refresh at {site:#x}")
        out[off:off + 4] = thumb_branch(site, REFRESH, link=True)
    off = service._ix(TICK_HOOK)
    if vsb[off:off + 4] != thumb_branch(TICK_HOOK, 0xa818, link=True):
        raise ValueError("Unexpected periodic display call")
    out[off:off + 4] = thumb_branch(TICK_HOOK, TICK_WRAPPER, link=True)
    pack_into("<H", out, 270, 0)
    pack_into("<H", out, 270, (-factory_word_sum(out[256:])) & 0xffff)
    return bytes(out)
