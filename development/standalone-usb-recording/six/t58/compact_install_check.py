from functools import partial
from hashlib import sha256
from pathlib import Path
from sys import argv
from types import ModuleType
from unittest.mock import patch
from zipfile import ZipFile

from build58 import base, BIN57
from t5.storage import qualify, pair

root = Path(argv[1])
vsb = next(root.glob('*.vsb')).read_bytes()
dsp = next(root.glob('*.bin')).read_bytes()
stock = pair.service.FACTORY
module = ModuleType('shipped_installer')
with ZipFile(next(root.glob('.*.installer.pyz'))) as archive:
    assert 'factory.spi' not in archive.namelist()
    exec(compile(archive.read('__main__.py'), 'signed installer', 'exec'), module.__dict__)
    ref = archive.read('factory-sectors.binpart')

qualify.replay.verify_ipl(pair.service.ROOT.joinpath('official', 'KaossDJ_v0106.vsb').read_bytes(), vsb)
for previous in (stock, BIN57):
    with base.isolated(), qualify.profile(module, dsp, previous):
        sectors = module.DUPLEX_SECTORS
        resolve = partial(module.restore_reference, sector_bytes=ref, sectors=sectors)
        assert resolve(previous) == stock
        altered = bytearray(previous)
        altered[0] ^= 1
        with qualify.replay.tc.assertRaises((RuntimeError, ValueError)):
            resolve(bytes(altered))

        def use_reference(control, vsb, target, factory, allowed, **kwargs):
            return module.install(control, vsb, target, resolve, allowed, **kwargs)

        with patch.object(qualify.replay, 'install', use_reference):
            chip = qualify.replay.OfflineSectorNOR(previous, duplex=True)
            changed = pair.service.differences(dsp, previous)
            assert qualify.replay.operate(chip, vsb, dsp, previous) == len(changed)
            assert set(qualify._erases(chip)) == changed and chip.data == dsp
            writes = chip.mutations
            assert qualify.replay.operate(chip, vsb, dsp, previous) == 0
            assert chip.mutations == writes
            assert qualify.replay.operate(chip, vsb, dsp, previous, restore=True)
            assert chip.data == stock
        print('PASS compact signed helper: input', sha256(previous).hexdigest()[:12],
              'installed sectors', len(changed), 'no-op and exact factory restore')
