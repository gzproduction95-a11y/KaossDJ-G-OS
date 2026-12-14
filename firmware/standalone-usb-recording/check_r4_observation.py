"""Replay the R4 residual kernel on KDP7 ADC data with modeled return paths. Offline only."""
from argparse import ArgumentParser
from hashlib import sha256
from json import loads
from pathlib import Path
from struct import pack, unpack

from check_master_hardware_replay import read_record
from check_dsp_mix import ENTRY, HALT, SIM_OPTIONS, call, constant, halfwords, make_elf, readout, run_elf
from extract_dsp_region import extract_region

DELIVERY = Path(__file__).resolve().parents[1] / '固件交付'
R4 = DELIVERY / 'KDP8-R4'
KERNEL, STATE, BUFFER = 0xe7f6e8, 0x300000, 0x400000


def observation():
    raw = (R4 / 'R4-20261213-171532-4f6be6.json').read_bytes()
    assert sha256(raw).hexdigest() == 'dde3080954b61b024bf8127a9ca726ab43cbc2e8c756fe213fe8af0e0ce65892'
    log = loads(raw)
    assert log['complete'] and log['code'] == 'dsp_68'
    rows = log['rows']
    assert len(rows) == 52 and rows[-1]['ms'] - rows[0]['ms'] == 5948
    assert all((r['opened'], r['token'], r['gain_hold'], r['capture'], r['phase'],
                r['usb_slots'], r['dsp']) == (1, 2, 8192, 1, 0, [0]*3, rows[0]['dsp']) for r in rows)
    assert all(len({r[key] for r in rows}) > 1 for key in ['usb_read', 'usb_write', 'frame'])
    d = rows[0]['dsp']
    assert d['comparable'] and d['status'] == 68 and d['seed_low'] == 1
    word = (d['seed_low'] << 24 | d['mean_error'] << 9 | d['inverted'] << 8 |
            (64-d['delay'])*2 | (d['source'] == 'R'))
    assert word == 0x01ffff01
    return word


def emulate(sim, kernel, window):
    program = (constant(14, 0x2f000) + constant(11, STATE) + call(KERNEL)
               + readout(((STATE+24, 8),)) + halfwords(0x6000, HALT))
    state = pack('<9I', BUFFER, 96, 1, 8192, 1, 0, 0, 0, 0)
    elf = make_elf([('.main', ENTRY, program), ('.kernel', KERNEL, kernel),
                    ('.state', STATE, state), ('.input', BUFFER, window)])
    status, word = unpack('<II', run_elf(sim, SIM_OPTIONS, elf, 8))
    assert status | 64 == 68
    return word


def check(sim):
    observed = observation()
    image = (R4 / 'KDP8_R4_DSP.bin').read_bytes()
    assert sha256(image).hexdigest() == 'bd3ed5ff34ff7351936769d9ddf9fb61b5b7eae5c1127cc5f3dbbe8c9a87302e'
    kernel = extract_region(image, 2, KERNEL, 136)
    frames, _ = read_record(DELIVERY / '通用诊断-一次安装测试/Master-47c42e0b-a398-447e-a73b-2dfb33f89481.json')
    # Use the original stereo A ADC as input. KDP7 did not capture the actual return.
    for name, start, lag, lane, transform in [
        ('exact inverted R', 293, 64, 3, lambda x: -x),
        ('drop four bits', 277, 28, 2, lambda x: x & ~15),
        ('all zero', 293, 28, 2, lambda x: 0),
        ('L long delay', 293, 68, 2, lambda x: x),
        ('L half scale', 277, 28, 2, lambda x: x >> 1),
        ('other ADC', 106, 28, 0, lambda x: x),
    ]:
        window = bytearray()
        for t in range(start, start+96):
            source = frames[t-lag]
            back = [transform(source[k] >> 8) << 8 for k in (lane, lane ^ 1)]
            window += pack('<4i', *frames[t][2:4], *back)
        word = emulate(sim, kernel, window)
        mae = (word >> 9) & 32767
        print(f'{name:18s} {word:#010x} error={mae} same={word == observed}')
        if name == 'exact inverted R':
            assert word == 0x01000101
        elif name == 'drop four bits':
            assert mae <= 15
        elif name == 'all zero':
            assert not word & 256
        else:
            assert word == observed


if __name__ == '__main__':
    parser = ArgumentParser()
    parser.add_argument('--sim', required=True)
    check(parser.parse_args().sim)
