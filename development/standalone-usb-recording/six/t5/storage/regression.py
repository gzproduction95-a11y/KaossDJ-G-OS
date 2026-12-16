"""Validate the supplied T5 candidate with live local firmware emulators."""

from contextlib import contextmanager
from importlib import import_module
from pathlib import Path
from random import Random
from struct import unpack_from
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from check_dsp_trace_layout import loaded_ranges
from extract_dsp_region import extract_region
from provision_mac import verify_unit
from provision_session import FAILED, read_status
from recovery_session import read_twice
from universal_diagnostic import read_region

from t5.panel import check_panel

from . import pair, qualify, release, spi


HERE = Path(__file__).resolve().parent
INHERITED = ('mcu', 'beat', 'stress', 'six', 'chain', 'replay', 'extra', 'snap')
SUITES = ('panel', 'mcu', 'beat', 'stress', 'six', 'chain', 'replay', 'extra', 'snap',
          'probe', 'btt', 'recovery', 'read', 'package')


@contextmanager
def inherited(candidate):
    """Feed exact T5 bytes to T4's normal test entry points for each session."""
    import check_beat
    import test_six
    import validate as previous

    def get_pair():
        return candidate.runtime_pair

    mcu, dsp = previous.m, previous.rt
    render, duplex = previous.render, previous.check_duplex_dsp
    old_source = dsp.source

    def fixtures(raw):
        native, extra = old_source(raw)
        for address, end in loaded_ranges(raw)[1]:
            if (spi.DSP_EXTENSION_START <= address < spi.DSP_EXTENSION_END or
                    spi.DSP_RAM_START <= address < 0xe80000):
                extra[address] = extract_region(raw, 2, address, end-address)
        return native, extra

    runtime = {key: getattr(dsp, key) for key in ('BATCH', 'INPUT', 'UART_INPUT', 'UART_OBJECT', 'PREPARE_HISTORY')}
    with (
        check_panel.extended_boot_budget(),
        patch.object(previous, 'build6', get_pair),
        patch.multiple(dsp, source=fixtures, **runtime),
        patch.object(mcu, 'target', candidate.dsp, create=True),
        patch.multiple(mcu, vsb=candidate.vsb, stage=candidate.stage,
                       boot=candidate.ipl, entries=candidate.entries, create=True),
        patch.multiple(render, source=fixtures, make_image=lambda: candidate.dsp),
        patch.object(duplex, 'source', fixtures),
        patch.object(previous.candidate, 'build6', get_pair),
        patch.object(previous.candidate.beat, 'build', get_pair),
        patch.object(check_beat, 'build', get_pair),
        patch.object(test_six, 'build6', get_pair),
        patch.object(sys, 'argv', list(sys.argv)),
    ):
        previous.scope()
        # Native UART byte mode insists its injected byte queue follows the
        # synthetic audio buffer. These are simulator addresses only.
        dsp.UART_INPUT = 0x1200000
        test_six.transmit.cache_clear()
        try:
            with patch.object(previous, 'scope'), patch.dict(sys.modules):
                yield previous
        finally:
            test_six.transmit.cache_clear()


def probes(candidate):
    from test_probe import bench, host

    off, _ = bench(candidate.dsp, False)
    on, messages = bench(candidate.dsp, True)
    assert off == on
    host(messages)
    print('PASS actual T5 probe and ARM EP0 readout, 410 audio blocks match probe off')


def verify_fixture(candidate, blocks, patches):
    """Check candidate bytes in the final inherited audio harness ELF."""
    from side import asm

    with inherited(candidate) as previous:
        dsp = previous.rt
        stock, extras = dsp.source(candidate.dsp)
        elf = dsp.fixture(stock, extras, None, asm, bytes(128), 28, 1, 3, True,
                          configured=True, installed=True, gate_commands=(), blocks=1)

    assert elf[:7] == b'\x7fELF\x01\x01\x01'
    offset = unpack_from('<I', elf, 28)[0]
    step, count = unpack_from('<2H', elf, 42)
    regions = []
    for i in range(count):
        kind, start, address, _, size, _, _, _ = unpack_from('<8I', elf, offset + i*step)
        if kind == 1:
            regions.append((address, elf[start:start+size]))
    for address, payload in {**blocks, **patches}.items():
        expected = bytes(payload)
        mapped = [(base, data) for base, data in regions if base <= address and address+len(expected) <= base+len(data)]
        assert len(mapped) == 1, (hex(address), len(mapped))
        base, data = mapped[0]
        assert data[address-base:address-base+len(expected)] == expected, hex(address)
    print('PASS inherited ELF carries', len(blocks), 'extension regions and', len(patches), 'DSP edits')


def btt(candidate):
    import check_dsp_master_runtime as dsp

    paths = [str(HERE.parent.parent/'t4'/'btt'), str(HERE.parent.parent/'t33')]
    with (
        patch.object(sys, 'path', [*paths, *sys.path]),
        patch.object(dsp, 'INPUT', 0x520000),
        patch.dict(sys.modules, integrate=import_module('t4.btt.integrate')),
    ):
        for module in ('test_btt', 'linked', 'panel'):
            sys.modules[module] = import_module(f't4.btt.{module}')
        test = import_module('t4.btt.regression')
        test.start(lambda: candidate.runtime_pair)
        pcm = test.region(candidate.dsp)
        rows = test.verify(candidate.dsp)
        test.relay(rows)
        test.quantize()
        test.test(pcm)
        test.standalone(pcm)
    print('PASS actual T5 BTT, DSP-to-SSI-to-ARM relay, timing and quantization')


def recovery(candidate):
    replay = qualify.replay
    assert candidate.ipl == replay.IPL
    replay.verify_ipl(spi.T4_VSB, candidate.vsb)
    replay.verify_ipl(candidate.vsb, candidate.rollback_vsb)
    replay.verify_ipl(candidate.vsb, (pair.service.ROOT/'official/KaossDJ_v0106.vsb').read_bytes())
    qualify.install(candidate.vsb, candidate.dsp, candidate.rollback_vsb)
    with qualify.profile(qualify.installer(), candidate.dsp, spi.T4_BIN):
        replay.checks(candidate.vsb, candidate.dsp, spi.T4_BIN)


def native_read(candidate):
    replay = qualify.replay
    with qualify.profile(qualify.installer(), candidate.dsp, spi.T4_BIN):
        stuck = replay.OfflineSectorNOR(pair.service.FACTORY, duplex=True, stuck_busy=True)
        control, poll = replay.attach(stuck, candidate.vsb, candidate.dsp, spi.T4_BIN)
        first = pair.sectors(candidate.dsp)[0]
        with replay.tc.assertRaisesRegex(RuntimeError, '错误码 3$'):
            replay.provision_sector(control, 0, candidate.dsp[first:first+4096], restore=False, wait=poll, duplex=True)
        state = read_status(control, duplex=True)
        assert state.phase == FAILED and state.error == 3 and stuck.mutations == 1
        assert control(0xc0, 0xa1, 0, 0, 60) is None
        chip = replay.OfflineSectorNOR(candidate.dsp, duplex=True)
        control, _ = replay.attach(chip, candidate.vsb, candidate.dsp, spi.T4_BIN)
        verify_unit(control)
        assert read_region(control, 'mcu-flash', 0x5000, len(candidate.vsb)-256) == candidate.vsb[256:]
        assert read_twice(control, lambda *_: None, progress_parts=32) == candidate.dsp
        assert chip.mutations == 0
    print('PASS native SPI double-read via ARM USB, busy timeout, exact full image')


def packaging(candidate):
    """Produce and inspect temporary helpers, skipping private-key operations."""
    with TemporaryDirectory(dir=HERE) as temporary:
        root = Path(temporary)
        forward = root/'t5'
        backward = root/'t4-return'
        forward.mkdir()
        backward.mkdir()
        t5_vsb, t5_bin = forward/'candidate.vsb', forward/'candidate.bin'
        t4_vsb, t4_bin = backward/'candidate.vsb', backward/'candidate.bin'
        for path, data in ((t5_vsb, candidate.vsb), (t5_bin, candidate.dsp),
                           (t4_vsb, candidate.rollback_vsb), (t4_bin, spi.T4_BIN)):
            path.write_bytes(data)
        for vsb, dsp, previous in ((t5_vsb, t5_bin, t4_bin), (t4_vsb, t4_bin, t5_bin)):
            with patch('subprocess.run') as compile, patch.object(pair.service, 'run') as sign:
                pair.package(vsb, dsp, previous)
                assert sign.call_count == 1 and compile.call_count == 2
            helper = next(vsb.parent.glob('*.pyz'))
            with ZipFile(helper) as archive:
                assert archive.testzip() is None and archive.read('factory.spi') == pair.service.FACTORY
    print('PASS updater plan and packaged helper bytes for T5 and exact T4 return, no signing')


def run(candidate, suites=SUITES):
    """Run named suites against one existing candidate without publishing it."""
    print('T5 CANDIDATE', *candidate.hashes)
    for name in suites:
        if name == 'panel':
            check_panel.run(candidate.runtime_pair)
        elif name in INHERITED or name in ('probe', 'btt'):
            with inherited(candidate) as previous:
                if name == 'probe':
                    probes(candidate)
                elif name == 'btt':
                    btt(candidate)
                else:
                    previous.main(name)
        elif name == 'recovery':
            recovery(candidate)
        elif name == 'read':
            native_read(candidate)
        elif name == 'package':
            packaging(candidate)
        else:
            raise ValueError(f'Unknown T5 regression suite {name}')
        print('PASS T5 suite', name)


def smoke(suites):
    blocks = {spi.DSP_EXTENSION_START: Random(72551).randbytes(2048)}
    run(release.build(blocks, {}), suites)


if __name__ == '__main__':
    smoke(sys.argv[1:] or SUITES)
