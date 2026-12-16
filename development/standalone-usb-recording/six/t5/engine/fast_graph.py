"""Offline pilot optimizations of a native Blackfin FX graph."""

from extract_dsp_region import extract_region

ORIGIN = 0xFFA03276
END = 0xFFA0394C
PREFIX_END = 0xFFA03616
DRY_START, DRY_END = 0xFFA03722, 0xFFA03792
FINAL_START, FINAL_END = 0xFFA0383E, 0xFFA03912

# For detached graphs whose two shaper flags stay zero for the lifetime of
# the context. These instructions stop advancing the disabled shaper state.
DRY = f""" .text
P5+=12;
P3+=16;
I1=P3;
JUMP.S rest;
.org {DRY_END - DRY_START}
rest:
"""
FINAL = f""" .text
P5+=24;
[P1++]=R0;
A1=R4.H*R1.L (M), A0=R4.H*R1.H;
A1=A1>>>15;
R1=(A0+=A1);
JUMP.S rest;
.org {FINAL_END - FINAL_START}
rest:
"""

# The factory loop first prepares lane 1, then runs this loop for lanes 2–4.
# The unrolled lane at the end is lane 5. With one loop iteration it is lane
# 3, so advance the same argument and smoothing pointers over lanes 4–5.
THREE_INPUTS = f""" .text
.org {0xFFA033D4 - ORIGIN}
JUMP.L finish_third;
.org {0xFFA033E8 - ORIGIN}
continue_inputs:
.org {{helper}}
finish_third:
A1=A1>>>15;
R1=(A0+=A1);
[P3++]=R0;
[P3++]=R1;
P5+=32;
P4=B0;
P4+=60;
I0=P4;
R2=[P5++];
R3=[P5++];
JUMP.L continue_inputs;
"""
THREE_CALLBACKS = f""" .text
P5+=16;
JUMP.S callbacks_done;
.org {0xFFA03456 - 0xFFA0344A}
callbacks_done:
"""
THREE_SENDS = f""" .text
[FP-32]=R3;
P5+=4;
P4=B0;
P4+=60;
P4+=20;
I0=P4;
R0=[FP-12];
R2=[I0++];
A1=R2.H*R0.L (M), A0=R2.H*R0.H || R0=[FP-20] || R2=[I0++];
A1+=R2.H*R0.L (M), A0+=R2.H*R0.H || R0=[FP-28] || R2=[I0++];
A1+=R2.H*R0.L (M), A0+=R2.H*R0.H;
A1=A1>>>15;
P4+=20;
I0=P4;
R0=(A0+=A1) || R1=[FP-16] || R3=[I0++];
A1=R3.H*R1.L (M), A0=R3.H*R1.H || R1=[FP-24] || R3=[I0++];
A1+=R3.H*R1.L (M), A0+=R3.H*R1.H || R1=[FP-32] || R3=[I0++];
A1+=R3.H*R1.L (M), A0+=R3.H*R1.H;
A1=A1>>>15;
P4+=20;
I0=P4;
R1=(A0+=A1);
JUMP.S sends_done;
.org {0xFFA03616 - 0xFFA03562}
sends_done:
"""


def inline_tone_filter():
    # Original B20650 treats P4+0/4 as samples, +8/+12 as input
    # history, +16/+20 as output history. R2 is live across this site.
    src = ["R4.H=0x7fff; R5.H=0x8001; R6.H=0x7ff8; R7=1;"]
    for channel in (0, 4):
        src += [
            f"R0=[P4+{channel}]; R1=[P4+{channel + 8}];",
            f"[P4+{channel + 8}]=R0;",
            "A1=R4.H*R0.L (M), A0=R4.H*R0.H;",
            f"A1+=R5.H*R1.L (M), A0+=R5.H*R1.H || R0=[P4+{channel + 16}] || NOP;",
            "A1+=R6.H*R0.L (M), A0+=R6.H*R0.H;",
            "A1=A1>>>15;",
            "R0=(A0+=A1);",
            "CC=R0<0; R1=R0+R7 (S); IF CC R0=R1;",
            f"[P4+{channel + 16}]=R0;",
        ]
    return '\n'.join(src)


def build(raw, assemble, *, disable_shapers=False, three_slots=False, inline_fixed=False):
    core = bytearray(extract_region(raw, 2, ORIGIN, END - ORIGIN))

    def patch(site, old, payload):
        start = site - ORIGIN
        assert core[start:start + len(old)] == old
        core[start:start + len(payload)] = payload

    if disable_shapers:
        for start, end, source, signature in (
            (DRY_START, DRY_END, DRY, b'\x03\xc8\x00\x18'),
            (FINAL_START, FINAL_END, FINAL, b'\x2a\x90\x2f\x90'),
        ):
            edited = assemble(source)
            assert len(edited) == end - start
            patch(start, signature, edited)
    if three_slots:
        continuation = b''
        helper = END - ORIGIN
        if not (disable_shapers or inline_fixed):
            continuation = assemble('.text\nP4.L=0x3616; P4.H=0xffa0; JUMP(P4);\n')
            assert core[PREFIX_END - ORIGIN:PREFIX_END - ORIGIN + 2] == b'\xa1\x32'
            helper = PREFIX_END - ORIGIN + len(continuation)
        patch(0xFFA03334, b'\x1c\x68', assemble('.text\nP4=1;\n'))
        stream = assemble(THREE_INPUTS.format(helper=helper))
        offset = 0xFFA033D4 - ORIGIN
        patch(0xFFA033D4, b'\x83\xce\x88\x11', stream[offset:offset + 4])
        patch(0xFFA0344A, b'\x68\x90\x28\x90', assemble(THREE_CALLBACKS))
        patch(0xFFA03562, b'\x10\xc8\x08\x86', assemble(THREE_SENDS))
        if continuation:
            core = core[:PREFIX_END - ORIGIN] + continuation
        core.extend(stream[helper:])
    if inline_fixed:
        clip = extract_region(raw, 2, 0xFFA031B8, 0xFFA0326E - 0xFFA031B8)
        clip_words = ','.join(hex(int.from_bytes(clip[i:i + 2], 'little'))
                              for i in range(0, len(clip), 2))
        for start, end, signature, source in (
            (0xFFA03634, 0xFFA0363E, b'\x48\xe1\xa0\xff', 'P0=P4;\n.short ' + clip_words),
            (0xFFA03678, 0xFFA03684, b'\x44\x30\x48\xe1', inline_tone_filter()),
        ):
            helper = len(core)
            code = assemble(f""".text
.org {start - ORIGIN}
JUMP.L inline;
.org {end - ORIGIN}
resume:
.org {helper}
inline:
{source}
JUMP.L resume;
""")
            patch(start, signature, code[start - ORIGIN:start - ORIGIN + 4])
            core.extend(code[helper:])
    return bytes(core)


def production(raw, assemble, address=0xCD8000):
    """One immutable optimized graph shared by both independently loaded contexts."""
    if address % 4 or not 0xCD8000 <= address < 0xCDC000:
        raise ValueError('Place the optimized graph on a word boundary in the T5 code window.')
    payload = build(raw, assemble, inline_fixed=True)
    assert address + len(payload) <= 0xCDC000
    return {
        'blocks': {address: payload},
        'dispatch_parameters': {'primary_graph': address, 'shadow_graph': address},
    }
