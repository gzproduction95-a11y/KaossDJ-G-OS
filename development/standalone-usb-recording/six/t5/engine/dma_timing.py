"""Measure the full synchronous MDMA surrogate separately from DSP work."""

import struct

import native_dual as bench

dsp = bench.dsp
ENTRY_WRITE = 0x5F000
ENTRY_READ = 0x5F080
COUNTER = 0x5F100
SAMPLES_PTR = 0x5F108
DUMP = 0x5F200
SAMPLES = 0x06B00000


def handler(target):
    load = bench.factory.load
    return f"""
.text
[--SP]=RETS;
[--SP]=P1;
[--SP]=R4;
{load('P1', target)}
R4=CYCLES;
[--SP]=R4;
CALL (P1);
R4=CYCLES;
[--SP]=R5;
R5=[SP+4];
R4=R4-R5;
{load('P1', COUNTER)}
R5=[P1]; R5=R5+R4; [P1++]=R5;
R5=[P1]; R5+=1; [P1]=R5;
R5=[SP++];
SP+=4;
R4=[SP++];
P1=[SP++];
RETS=[SP++];
RTS;
"""


def runner(size, events):
    load = bench.factory.load
    source = bench.realtime.runner_asm(size, events)
    reset = f"""{load('P0', COUNTER)}
R0=0; [P0++]=R0; [P0]=R0;
"""
    capture = f"""{load('P0', SAMPLES_PTR)}
P1=[P0];
[P1++]=R0;
{load('P2', COUNTER)}
R1=[P2++]; [P1++]=R1;
R1=[P2]; [P1++]=R1;
[P0]=P1;
"""
    return source.replace('block:\n', 'block:\n' + reset, 1).replace(
        'R0=R0-R1;', 'R0=R0-R1;\n' + capture, 1)


def dump(size):
    load = bench.factory.load
    return f"""
.text
{load('P0', size)}
{load('P1', SAMPLES)}
LSETUP(read, emit) LC0=P0;
read: R0=B[P1++] (Z);
emit: OUTC R0;
RTS;
"""


def calibrate(engine):
    address = 0x5F300
    results = 0x5F400
    load = bench.factory.load
    source = f"""
.text
LINK 0;
{load('P0', results)}
R0=SYSCFG; BITSET(R0,1); SYSCFG=R0;
{load('P1', address + 0x80)}
R4=CYCLES;
R0=CYCLES;
R0=R0-R4; [P0++]=R0;
R4=CYCLES;
[--SP]=R4;
R0=CYCLES;
R4=[SP++]; R0=R0-R4; [P0++]=R0;
R4=CYCLES;
CALL sample;
R0=CYCLES;
R0=R0-R4; [P0++]=R0;
R4=CYCLES;
CALL (P1);
R0=CYCLES;
R0=R0-R4; [P0++]=R0;
R4=CYCLES;
NOP;
R0=CYCLES;
R0=R0-R4; [P0]=R0;
UNLINK;
RTS;
.org 0x80
sample: RTS;
"""
    code = (dsp.constant(14, dsp.STACK - 128) + dsp.call(address) +
            dsp.readout(((results, 20),)) + dsp.halfwords(0x6000, dsp.HALT))
    measured = bench.run(engine, {results: bytes(20)}, code,
                         {'calibrate': (address, source)}, 128, 20)
    reference, push, direct, indirect, nop = struct.unpack('<5I', measured)
    return push - reference + indirect - direct, nop - reference, reference


def native_issue_cost(engine, reference):
    """Execute both exact native issue sequences with a RAM-backed DMA register file."""
    load = bench.factory.load
    addresses = (0xFFA0340E, 0xFFA034AE)
    source = []
    for address, size in zip(addresses, (20, 32)):
        words = struct.unpack(f'<{size // 2}H', engine.region(address, size))
        source.append('.short ' + ','.join(f'0x{word:04x}' for word in words))
    register_file = 0x5F600
    timing = 0x5F580
    address = 0x5F300
    data = bytearray(0x140)
    struct.pack_into('<2I', data, 0x20, register_file + 16, register_file + 24)
    for off, pt in ((0x108, 0), (0x10C, 8), (0x114, 16), (0x118, 24)):
        struct.pack_into('<I', data, off, register_file + pt)
    asm = f"""
.text
LINK 12;
R0=SYSCFG; BITSET(R0,1); SYSCFG=R0;
{load('P4', register_file)}
[FP-8]=P4;
{load('P0', register_file)}
{load('P1', register_file + 8)}
{load('P2', register_file + 16)}
{load('P3', register_file + 24)}
{load('P5', register_file + 0x20)}
R0=0; R1=0; R2=0; R3=0; R4=0;
R6=CYCLES;
{source[0]}
R7=CYCLES;
R7=R7-R6;
{load('P2', timing)}
[P2]=R7;
{load('P0', register_file)}
{load('P1', register_file + 8)}
{load('P4', register_file)}
R6=CYCLES;
{source[1]}
R7=CYCLES;
R7=R7-R6;
{load('P2', timing + 4)}
[P2]=R7;
UNLINK;
RTS;
"""
    code = (dsp.constant(14, dsp.STACK - 128) + dsp.call(address) +
            dsp.readout(((timing, 8),)) + dsp.halfwords(0x6000, dsp.HALT))
    result = bench.run(engine, {register_file: data, timing: bytes(8)}, code,
                       {'issue_cost': (address, asm)}, 128, 8)
    return tuple(value - reference for value in struct.unpack('<II', result))


def test(engine, image, code, put, size, events, audio, kernels):
    count = size // 32
    test_image = dict(image)
    test_image.update({COUNTER: bytes(8), SAMPLES_PTR: struct.pack('<I', SAMPLES)})
    test_code = code[:-4] + dsp.call(DUMP) + code[-4:]
    routines = {
        'run': (bench.factory.RUN_CHAIN, runner(size, events)),
        'dump_cycles': (DUMP, dump(12 * count)),
        'profile_write': (ENTRY_WRITE, handler(0x51000)),
        'profile_read': (ENTRY_READ, handler(0x51040)),
    }
    baseline = bench.run(engine, test_image, test_code, routines, size // 8, 4 * size + 8 + 12 * count)
    for kernel in set(kernels):
        for site, target, width in ((0xFFA0340E, ENTRY_WRITE, 20), (0xFFA034AE, ENTRY_READ, 32)):
            address = site - bench.MIX + kernel
            put(address, bench.fx.branch_to_fixture(address, target, width))
    metered = bench.run(engine, test_image, test_code, routines, size // 8, len(baseline))
    assert baseline[2 * size:4 * size] == metered[2 * size:4 * size] == audio
    normal = list(struct.iter_unpack('<III', baseline[4 * size + 8:]))
    wrapped = list(struct.iter_unpack('<III', metered[4 * size + 8:]))
    assert len(normal) == len(wrapped) == count
    correction, nop, reference = calibrate(engine)
    write_issue, read_issue = native_issue_cost(engine, reference)
    issue = []
    outer = []
    outside = []
    for (raw, zero_cycles, zero_calls), (instrumented, handler_cycles, calls) in zip(normal, wrapped):
        assert not zero_cycles and not zero_calls and instrumented >= raw
        assert calls and calls % 2 == 0 and handler_cycles > 0
        unmodeled = raw - handler_cycles + correction * calls
        outer.append(unmodeled)
        # Each write/read pair has eight/fourteen padding NOPs in the two
        # model sites. The equivalent factory issue instructions and any real
        # channel wait still have to be accounted for.
        outside.append(unmodeled - 11 * nop * calls)
        issue.append(outside[-1] + (write_issue + read_issue) * calls // 2)
    print(f'Full software handler measurement: raw peak {max(x[0] for x in normal)}, '
          f'handler peak {max(x[1] for x in wrapped)}, calls {max(x[2] for x in wrapped)}, '
          f'outside handler {max(outer)}, outside handler and padding {max(outside)}. '
          f'Calibration {correction} cycles/call, {nop} cycles/NOP. '
          f'With native issue to RAM-backed registers ({write_issue}+{read_issue} cycles/pair): '
          f'{max(issue)} cycles. Actual hardware waits excluded.', flush=True)
