"""Verify the inlined B20650 postfilter on signed boundary states and random inputs."""

import itertools
import random
import struct

import native_dual as bench
import fast_graph

STOCK_INPUT = 0x100000
INLINE_INPUT = 0x180000
INLINE = 0x5E000
DRIVER = 0x5E100


def verify(engine):
    limits = (-0x80000000, -0x7FFF0000, -65536, -1, 0, 1, 65535, 0x7FFF0000, 0x7FFFFFFF)
    rng = random.Random(79)
    states = list(itertools.product(limits, repeat=3))
    values = [(x, z, y, x, z, y) for x, y, z in states]
    values += [tuple(rng.randrange(-0x80000000, 0x80000000) for _ in range(6))
               for _ in range(8192)]
    samples = b''.join(struct.pack('<6i', *row) for row in values)
    image = bench.image_for(engine)
    image.update({STOCK_INPUT: samples, INLINE_INPUT: samples})
    load = bench.factory.load
    driver = f"""
.text
LINK 12;
[--SP]=(R7:4,P5:3);
{load('P3', STOCK_INPUT)}
{load('P4', INLINE_INPUT)}
{load('P5', len(values))}
sample_loop:
R0=P3;
{load('P1', 0xB20650)}
CALL (P1);
{load('P1', INLINE)}
CALL (P1);
P0=P3; P1=P4; P2=6;
LSETUP(compare, next_word) LC0=P2;
compare:
R0=[P0++]; R1=[P1++];
CC=R0==R1;
IF !CC JUMP failure;
next_word: NOP;
P3=P0; P4=P1;
P5+=-1;
CC=P5==0;
IF !CC JUMP sample_loop;
R0=90; OUTC R0;
(R7:4,P5:3)=[SP++];
UNLINK;
RTS;
failure:
EXCPT 1;
"""
    dsp = bench.dsp
    code = dsp.constant(14, dsp.STACK - 128) + dsp.call(DRIVER) + dsp.halfwords(0x6000, dsp.HALT)
    out = bench.run(engine, image, code,
                    {'inline': (INLINE, '.text\n' + fast_graph.inline_tone_filter() + '\nRTS;\n'),
                     'driver': (DRIVER, driver)}, len(values), 1)
    assert out == b'Z'
    print(f'{len(values)} exact stereo postfilter states, including signed boundaries', flush=True)


if __name__ == '__main__':
    engine = bench.fx.Engine(*bench.tool_paths())
    bench.setup_native(engine)
    verify(engine)
