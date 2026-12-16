"""Exercise both update stages and USB-only recovery against local machine models."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from struct import pack, iter_unpack
from tempfile import TemporaryDirectory
from unittest import TestCase
import sys

from build_duplex import build
from build_provision_diagnostic import compile_provisioning
from build_r9 import BIN, OUT
from check_dsp_mix import DUMP
from check_dsp_trace_observer import assemble
from check_provisioning import fixture
from check_r8_install import verify_display
from offline_spi_nor import ERASE, OfflineSectorNOR, SimulatedPowerLoss

PROJECT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PROJECT / path) for path in ('modern-updater', 'offline-audit')]
from dsp_gui_install import install
from check_readback_ipl_receiver import END, PACKET, START, boot_choice, replay


def check(vsb, target, ipl):
    r10 = OUT.parent / 'KDP8-R10'
    r101 = OUT.parent / 'KDP8-R10.1'
    r102 = OUT.parent / 'KDP8-R10.2'
    prior_vsb = (r102 / 'KaossDJ_1.06_KDP8_R10.2_USB_Duplex.vsb').read_bytes()
    same_dsp = (r102 / 'KDP8_R10.2_DSP.bin').read_bytes()
    assert target == same_dsp
    changed = {0x5000+i-256 for i,(a,b) in enumerate(zip(prior_vsb,vsb)) if a != b}
    assert len(vsb) == len(prior_vsb) and changed and changed <= {0x500e,0x500f,*range(0x8ab6,0x8aba),*range(0xea28,0xea38),*range(0xea74,0xea88),*range(0xf21c,0xf2e0)}
    assert sum(n[0] for n in iter_unpack('<H',vsb[256:])) % 65536 == 0
    prior_dsp = (r101 / 'KDP8_R10.1_DSP.bin').read_bytes()
    r10_dsp = (r10 / 'KDP8_R10_DSP.bin').read_bytes()
    r9_dsp = (OUT / BIN).read_bytes()
    factory_vsb = (PROJECT / 'official/KaossDJ_v0106.vsb').read_bytes()
    factory = DUMP.read_bytes()

    def packets(image):
        return [(address, image[256+address-START:256+address-START+PACKET])
                for address in range(START, END, PACKET)]

    result, image, trace = replay(ipl, prior_vsb[256:], packets(vsb))
    assert result == 'complete' and image == vsb[256:]
    assert all(address != 0xc800 for _,address,_ in trace)
    assert boot_choice(ipl, image) == 'application'
    assert boot_choice(ipl, image, force_ipl=True) == 'IPL'
    for page in (START, 0xe800, 0xf000):
        if ('erase', page) not in {(action,address) for action,address,_ in trace}:
            continue
        result, torn, _ = replay(ipl, prior_vsb[256:], packets(vsb), cut=('erase',page))
        assert result == 'cut' and boot_choice(ipl, torn) == 'IPL'
        assert replay(ipl, torn, packets(factory_vsb))[:2] == ('complete', factory_vsb[256:])
    print('Read-back IPL writes R10.3, skips its unchanged entry page and restores stock after a modeled power cut.')

    kernel = compile_provisioning(duplex=True)
    baselines = (same_dsp, prior_dsp, r10_dsp, r9_dsp, factory)
    allowed = [sha256(data).hexdigest() for data in baselines]

    def operate(chip, goal, restore=False):
        pipe, control, poll = fixture(vsb[256:], ipl, factory, target, kernel, chip, duplex=True)
        for address, value in ((0x400fe1d0, 0xfffffffe), (0x400fe200, 0xffffffff), (0x400fe400, 0xffffffff)):
            pipe.cpu.mem_write(address, pack('<I', value))
        verify_display(pipe)
        seen = []

        def read_model(_, progress):
            data = bytes(chip.data)
            for number in (1, 2):
                for offset in (len(data)//2, len(data)):
                    progress(number, offset, len(data))
            return data

        count = install(control, vsb, goal, factory, allowed, profile='duplex',
                        restore=restore, reader=read_model, wait=poll, start_write=lambda: None,
                        report=lambda fraction, label: seen.append((fraction, label)))
        fractions = [fraction for fraction, _ in seen]
        assert fractions == sorted(fractions) and max(fractions) < 1
        if count:
            assert any('已发送 256/4096 字节' in label for _, label in seen)
            assert any('等待设备确认写入' in label for _, label in seen)
            assert any('回读校验扇区' in label for _, label in seen)
            assert fractions[-1] == .99
        else:
            assert fractions[-1] == .45
        return count

    for baseline in baselines:
        chip = OfflineSectorNOR(baseline, duplex=True)
        expected = {a for a in range(0,len(target),4096) if baseline[a:a+4096] != target[a:a+4096]}
        if baseline == same_dsp:
            assert not expected
        if baseline == prior_dsp:
            assert expected == {0x80000}, expected
        assert operate(chip, target) == len(expected) and chip.data == target
        erased = {int.from_bytes(event[1:],'big') for event in chip.events if event[0] == ERASE}
        assert erased == expected
        count = chip.mutations
        assert operate(chip, target) == 0 and chip.mutations == count
    cut = OfflineSectorNOR(prior_dsp, duplex=True, cut_at=2)
    with TestCase().assertRaises(SimulatedPowerLoss):
        operate(cut, target)
    assert cut.data not in (prior_dsp,target)
    recovered = OfflineSectorNOR(cut.data, duplex=True)
    assert operate(recovered, factory, restore=True) > 0 and recovered.data == factory
    assert operate(recovered, target) > 0 and recovered.data == target
    print('Native USb updater verifies the expected sectors, skips reinstallation and restores torn DSP storage.')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--assembler', required=True)
    parser.add_argument('--objcopy', required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as temporary:
        folder = Path(temporary)
        app, flash, _, boot, _, _ = build(
            lambda text: assemble(text, args.assembler, args.objcopy, folder), folder)
        check(app, flash, boot)
