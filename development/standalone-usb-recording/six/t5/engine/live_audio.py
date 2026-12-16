"""Execute both real factory graphs through the T5 Standalone dispatch."""

import argparse
from hashlib import sha256
import struct

import dma_timing
import isr
import native_dual as bench
import shadow

dsp = bench.dsp
factory = bench.factory
realtime = bench.realtime
fx = bench.fx
TRACE = realtime.TRACE
DISPATCH_PROBE = 0x5B000
PRIMARY_PILOT = 0xCD8000
SHADOW_PILOT = 0xCD9000


def verify_t4_revert(engine):
    import integrate
    from inspect_live import raw
    from extract_dsp_region import extract_region

    path = bench.ROOT / '固件交付' / 'DualDeck-T4' / 'DualDeck_T4_DSP.bin'
    t4 = bytearray(path.read_bytes())
    t4_before = bytes(t4)
    old_entries = integrate.layout(raw)[1]
    isr.revert_t4_fx(t4, engine.stock, old_entries=old_entries)
    dispatch = isr.layout()
    isr.patch_routes(t4, dispatch.dispatch, factory=engine.stock)
    for address, size in isr.LEGACY_T4_SITES.items():
        assert extract_region(t4, 2, address, size) == extract_region(engine.stock, 2, address, size)
    for address in isr.ROUTES:
        assert extract_region(t4, 2, address, 8) == isr.route_patch(dispatch.dispatch)
    assert path.read_bytes() == t4_before
    print(f'Legacy hook revert + four Standalone route patches verified in memory '
          f'from {path.name} ({sha256(t4_before).hexdigest()[:12]})', flush=True)


def trace_dispatch(address):
    """Observe the dry bus before the dispatch and its result afterward."""
    load = factory.load
    return f"""
.text
LINK 20;
[SP+12]=R0;
[SP+16]=R1;
{load('P0', factory.METER + 4)}
P2=[P0];
{load('P1', isr.DATA + 0x908)}
R0=[P1]; R1=[P1+4]; [P2++]=R0; [P2++]=R1; [P0]=P2;
R0=[SP+12]; R1=[SP+16];
{load('P1', address)}
CALL(P1);
{load('P0', factory.METER + 4)}
P2=[P0];
{load('P1', isr.DATA + 0x918)}
R0=[P1]; R1=[P1+4]; [P2++]=R0; [P2++]=R1; [P0]=P2;
UNLINK;
RTS;
"""


def touch_events(frames, mode):
    schedule = (
        ((frames // 4, 42, 96, 65535), (frames // 2, 42, 96, 0),
         (3 * frames // 4, 103, 23, 65535)),
        ((3 * frames // 8, 81, 31, 65535), (5 * frames // 8, 81, 31, 0),
         (7 * frames // 8, 27, 88, 65535)),
    )
    native, detached = schedule
    if mode & isr.FREEZE_PRIMARY:
        native = ()
    if not mode & isr.ENGAGE_SHADOW:
        detached = ()
    return native, detached


def touch_schedule(frames, timelines):
    load = factory.load
    lines = []
    for index, events in enumerate(timelines):
        entry = 0xADE58E if index == 0 else shadow.new(0xADE58E)
        for event, (block, x, y, pressure) in enumerate(events):
            assert block % 4 == 0
            label = f'event_{index}_{event}'
            lines.extend((load('R0', (frames - block) // 4),
                          'CC=R7==R0;', f'IF !CC JUMP {label};',
                          load('R0', 516 * x), load('R1', 516 * y),
                          load('R2', pressure), load('P1', entry),
                          'CALL (P1);', f'{label}: NOP;'))
    return '\n'.join(lines)


def verify(engine, first, second, mode, route, frames, rate, *, profile_dma=False, measure_direct=False, prune_primary=False, three_slots=False, touch=False, complete_dma=False, shadow_shapers=False, inline_fixed=False):
    image, put, code = bench.setup_standalone(engine, rate)
    graph = shadow.image()
    for address, data in graph.items():
        if address not in image and address != 0x2000:
            image[address] = bytearray(data)
    put(0xFF803B74, struct.pack('<I', route))
    put(shadow.GLOBAL + 0x88, struct.pack('<I', int(rate == 48000)))
    for site in isr.ROUTES:
        put(site, isr.route_patch(DISPATCH_PROBE))
    primary_graph = shadow_graph = isr.MIX
    generated = {}
    graphs = []
    for index, (stage, address) in enumerate(((first, PRIMARY_PILOT), (second, SHADOW_PILOT))):
        trim = three_slots and bench.modules(engine, stage[0])[3:] == (1, 1)
        shapers = bool(index and shadow_shapers)
        key = (trim, shapers, inline_fixed)
        if not any(key):
            graphs.append(isr.MIX)
            continue
        if key not in generated:
            image[address] = bench.simulated_fast_graph(engine, address, three_slots=trim,
                                                       disable_shapers=shapers,
                                                       inline_fixed=inline_fixed)
            generated[key] = address
        graphs.append(generated[key])
    primary_graph, shadow_graph = graphs
    dispatch = isr.layout(primary_graph=primary_graph, shadow_graph=shadow_graph,
                          legacy_graph=primary_graph)
    image[dispatch.dispatch] = dispatch.payload
    image[isr.MODE] = struct.pack('<I', mode)
    pcm = factory.make_input(frames)
    image[realtime.INPUT] = pcm
    image[factory.METER] = struct.pack('<2I', 0, TRACE)
    code += factory.preset(engine, *first)
    if mode & isr.ENGAGE_SHADOW:
        code += dsp.call(shadow.new(0xAD517C)) + dsp.call(shadow.new(0xADEBDA))
        code += shadow.prepare(second[0], *second[1], second[2]) + dsp.call(dispatch.prune_shadow)
    if prune_primary:
        # The last eight pairs of the fixed release list only copy from the
        # dummy page to the dummy sink. The primary deck entries stay in place.
        for start, config in ((0x3C0, 0x10005), (0x570, 0x10007)):
            code += fx.absolute_write(isr.DATA + start + 27 * 12 + 8, config)
    size = len(pcm)
    code += dsp.call(factory.RUN_CHAIN) + dsp.readout(((factory.METER, 8),))
    if profile_dma:
        image.update({bench.DMA_TOTALS: bytes(12), bench.DMA_PEAKS: bytes(12)})
        code += dsp.readout(((bench.DMA_PEAKS, 12),))
    code += dsp.halfwords(0x6000, dsp.HALT)
    timelines = touch_events(frames, mode) if touch else ((), ())
    events = touch_schedule(frames, timelines)
    routines = {
        'run': (factory.RUN_CHAIN, bench.profiled_runner(size, events) if profile_dma
                else realtime.runner_asm(size, events)),
        'probe': (DISPATCH_PROBE, trace_dispatch(dispatch.dispatch)),
    }
    out = bench.run(engine, image, code, routines, frames,
                    4 * size + (20 if profile_dma else 8), profile_dma)
    peak, end = struct.unpack_from('<II', out, 4 * size)
    assert end == TRACE + size * 2, 'Expected one routed FX dispatch per stereo frame.'
    ref = b''.join(out[offset:offset + 8] for offset in range(0, size * 2, 16))
    final = b''.join(out[offset + 8:offset + 16] for offset in range(0, size * 2, 16))
    active = []
    if not mode & (isr.BYPASS_PRIMARY | isr.FREEZE_PRIMARY):
        active.append((first, timelines[0]))
    if mode & isr.ENGAGE_SHADOW:
        active.append((second, timelines[1]))
    if mode & isr.SHADOW_FIRST:
        active.reverse()
    for stage, timeline in active:
        ref = bench.independent(engine, stage, ref, rate, timeline)
    bench.compare_bytes(tuple(stage[0] for stage, _ in active), final, ref)
    print(f'route={route}, mode={mode}, stages={tuple(stage[0] for stage, _ in active)}, '
          f'{frames} PCM frames match, SPORT0 = Master, '
          f'peak {peak}/{516096000 * 4 // rate}', flush=True)
    if profile_dma:
        outside, transfers, halfwords = struct.unpack_from('<III', out, size * 4 + 8)
        print(f'DMA profile maxima: {outside} cycles outside modeled transfer body, '
              f'{transfers} descriptors, {halfwords} halfwords', flush=True)
    if complete_dma:
        assert not profile_dma
        for site in isr.ROUTES:
            put(site, isr.route_patch(dispatch.dispatch))
        dma_timing.test(engine, image, code, put, size, events, out[2 * size:4 * size],
                        (primary_graph, shadow_graph))
    if measure_direct:
        for site in isr.ROUTES:
            put(site, isr.route_patch(dispatch.dispatch))
        direct = bench.run(engine, image, code, {'run': routines['run']}, frames,
                           len(out), profile_dma)
        assert out[2 * size:4 * size] == direct[2 * size:4 * size], 'Sample trace changed audio.'
        peak, unobserved_end = struct.unpack_from('<II', direct, 4 * size)
        assert unobserved_end == TRACE
        print(f'Direct DSP dispatch without sample trace: {peak} peak model cycles.', flush=True)
        if profile_dma:
            outside, transfers, halfwords = struct.unpack_from('<III', direct, 4 * size + 8)
            print(f'Direct DMA profile: {outside} cycles outside modeled transfer body, '
                  f'{transfers} descriptors, {halfwords} halfwords.', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pair', nargs=2, type=int, default=(52, 75), choices=range(1, 121))
    parser.add_argument('--frames', type=int, default=512)
    parser.add_argument('--rate', type=int, default=48000, choices=(44100, 48000))
    parser.add_argument('--route', type=int, nargs='+', default=[3], choices=range(4))
    parser.add_argument('--mode', type=int, nargs='+', default=[0, 1, 2, 3, 6, 8, 10], choices=range(16))
    parser.add_argument('--depth', type=int, nargs=2, default=(127, 127))
    parser.add_argument('--profile-dma', action='store_true')
    parser.add_argument('--measure-direct', action='store_true')
    parser.add_argument('--prune-primary', action='store_true')
    parser.add_argument('--three-slots', action='store_true')
    parser.add_argument('--touch', action='store_true')
    parser.add_argument('--complete-dma', action='store_true')
    parser.add_argument('--shadow-shapers', action='store_true')
    parser.add_argument('--inline-fixed', action='store_true')
    args = parser.parse_args()
    if args.frames <= 0 or args.frames % 4:
        parser.error('--frames must be a positive multiple of four')
    if args.touch and args.frames % 32:
        parser.error('--touch requires a frame count divisible by 32')
    if args.complete_dma and (args.profile_dma or args.measure_direct):
        parser.error('--complete-dma measures the direct kernel separately')
    if not all(0 <= value <= 127 for value in args.depth):
        parser.error('--depth requires values from 0 through 127')
    engine = fx.Engine(*bench.tool_paths())
    bench.setup_native(engine)
    verify_t4_revert(engine)
    first, second = zip(args.pair, ((106, 116), (95, 32)), args.depth)
    for route in args.route:
        for mode in args.mode:
            verify(engine, first, second, mode, route, args.frames, args.rate,
                   profile_dma=args.profile_dma, measure_direct=args.measure_direct,
                   prune_primary=args.prune_primary, three_slots=args.three_slots, touch=args.touch, complete_dma=args.complete_dma,
                   shadow_shapers=args.shadow_shapers,
                   inline_fixed=args.inline_fixed)


if __name__ == '__main__':
    main()
