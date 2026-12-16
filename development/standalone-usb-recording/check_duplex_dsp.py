"""Simulate the linked DSP selector with real R9 mixer and return instructions."""
from argparse import ArgumentParser
from pathlib import Path
from struct import pack_into, unpack_from
from tempfile import TemporaryDirectory

from check_dsp_master_block_gate import session_frame
from check_dsp_master_runtime import OPTIONS, banks, fixture, run_elf, source
from check_dsp_trace_observer import assemble
from check_r5_wiring import route_returns
from check_r6_hardware_marker import read_trace
from check_r9_dsp_probe import REGIONS
from dsp_duplex_layout import add_duplex_selector
from extract_dsp_region import extract_region

BLOCKS = 288
FIRST_USB = 72
LAST_USB = 88
REPORT_SIZE = 192
R9 = Path(__file__).resolve().parents[1] / '固件交付/KDP8-R9/KDP8_R9_DSP.bin'


def test(sim, asm):
    prior = R9.read_bytes()
    candidate, _, sections = add_duplex_selector(prior, asm)
    profiles = ((prior, tuple(sections.items())), (candidate, tuple(sections.items())))
    assert candidate != prior
    marker = read_trace()

    def render(index, *, usb=False, rotate=0, gain=8192, adc_a=620000, adc_b=-130000, master=127,
               fx=False, phase=False):
        raw, ranges = profiles[index]
        image, extra = source(raw)
        if index == 0:
            ranges = ((0xe7f100, 0x174), (0xe7f300, 368))
        extra.update({address: extract_region(raw, 2, address, length)
                      for address, length in (*REGIONS, *ranges)})
        signal = []
        for i in range(BLOCKS * 4):
            a = adc_a if FIRST_USB * 4 <= i < LAST_USB * 4 else 620000
            b = adc_b if FIRST_USB * 4 <= i < LAST_USB * 4 else -130000
            signal.append(((a+i*199, -a-i*151), (b-i*101, -b+i*71)))
        samples, _ = banks(28, BLOCKS, adc_frames=signal, count=BLOCKS, constant_gain=gain)
        route_returns(samples)
        for i in range(161, 4*BLOCKS):
            block, step = divmod(i, 4)
            address = block * 128 + step * 16
            if usb and FIRST_USB <= block < LAST_USB:
                digit = (step + rotate) & 3
                left = ((0x09000000 + i * 0x4400) & ~0x300) | (digit << 8)
                right = ((-0x05000000 - i * 0x2c00) & ~0x300) | ((digit ^ 3) << 8)
            else:
                offset = 2 * ((step - 1) % 4)
                left, right = (marker[offset] << 8, marker[offset+1] << 8)
            pack_into('<i', samples, address, left)
            pack_into('<i', samples, address+8, right)
        commands = [(0, 0xb6, 0x70, 127)] + [(1, *msg) for msg in session_frame(1, gain, 65)]
        commands += [(i, 0xb6, 0x75, 0x4d) for i in (26, 36, 52, 66, 94)]
        if phase:
            commands.extend(((FIRST_USB, 0xb6, 0x78, 0x51), (FIRST_USB+96, 0xb6, 0x78, 0)))
            commands.sort(key=lambda event: event[0])
        elf = fixture(image, extra, None, asm, samples, 28, BLOCKS, 3 if fx else 0, fx,
                      configured=True, installed=True, gate_commands=commands, blocks=BLOCKS, master=master)
        simopts = [x for x in OPTIONS if not x.startswith('--watch-cycles-break')]
        result = run_elf(sim, [*simopts, '--watch-cycles-break=100000000'], elf, BLOCKS * REPORT_SIZE + 400)
        return tuple(unpack_from('<48i', result, b * REPORT_SIZE) for b in range(BLOCKS))

    baseline = render(0)
    ordinary = render(1)
    assert baseline == ordinary, 'Selector changed the R9 RCA path'
    usb = render(1, usb=True)
    assert usb[:FIRST_USB] == ordinary[:FIRST_USB]
    assert usb[FIRST_USB:LAST_USB] != ordinary[FIRST_USB:LAST_USB]
    section = slice(FIRST_USB+1, LAST_USB-1)

    def pre(rows): return tuple(row[:8] for row in rows[section])

    for shift in (1, 2, 3):
        assert pre(render(1, usb=True, rotate=shift)) == pre(usb)
    assert pre(render(1, usb=True, adc_a=0x180000)) == pre(usb)
    assert pre(render(1, usb=True, adc_b=0x180000)) != pre(usb)
    tremolo = render(1, usb=True, fx=True)
    assert pre(tremolo) != pre(usb)
    phase = render(1, usb=True, fx=True, phase=True)
    assert phase[:FIRST_USB] == tremolo[:FIRST_USB], next(
        i for i in range(FIRST_USB) if phase[i] != tremolo[i])
    assert pre(phase) != pre(tremolo), 'Tremolo did not receive the phase reset'
    assert render(1, usb=True, phase=True) == usb, 'Phase command affected the dry path'
    mute = render(1, usb=True, master=0)
    assert all(not any(row[8:16]) for row in mute[section])
    assert pre(mute) == pre(usb)
    assert all(row[32::2] == tuple(x & ~255 for x in row[:8]) for row in usb[section])
    def difference(start, stop):
        return max(abs(x-y) for a, b in zip(usb[start:stop], ordinary[start:stop])
                   for x, y in zip(a[:8], b[:8]))

    # The factory DSP remembers earlier samples. Once the staged PCM is
    # removed, the difference must decay instead of replaying the USB input.
    digital = difference(FIRST_USB+1, LAST_USB-1)
    restored = difference(BLOCKS-16, BLOCKS)
    assert restored < digital // 10, (digital, restored)
    print('Linked DSP: R9 RCA unchanged; USB A replaces analog A for all four bank phases.')
    print('Analog B and factory effects contribute. Actual SPORT sends the mix before the Master knob.')
    print('Native UART beat event changes St Tremolo from the requested block. Effect bypass stays identical.')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for name in ('sim', 'assembler', 'objcopy'):
        parser.add_argument('--' + name, required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        test(args.sim, lambda content: assemble(content, args.assembler, args.objcopy, Path(temp)))
