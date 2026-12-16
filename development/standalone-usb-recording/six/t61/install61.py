from functools import partial
from hashlib import sha256
from pathlib import Path
from sys import argv
from types import ModuleType
from unittest.mock import patch
from zipfile import ZipFile

from build61 import base, BIN60, BIN59, BIN58, V60, previous
from json import loads
from t5.storage import qualify, pair

META = Path('kaossdj-kantrol.app/Contents/Resources/ReleaseMetadata')
def digest(data):
    return sha256(data).hexdigest()


root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parent/'staging/KaossDJ-G-2.0.4'
vsb = next(root.glob('*.vsb')).read_bytes()
dsp = next(root.glob('*.bin')).read_bytes()
stock = pair.service.FACTORY
module = ModuleType('shipped_installer')
installer = root/META/'.KaossDJ-G_OS204.vsb.installer.pyz'
if digest(installer.read_bytes()) != "c3b14c8a9924dfe80b00ab70a448dd304afaf3e1cc58d506289a0cce05cd8310":
    raise ValueError('Unexpected installer, use the published 2.0.4 package')
with ZipFile(installer) as archive:
    assert 'factory.spi' not in archive.namelist()
    exec(compile(archive.read('__main__.py'), 'signed installer', 'exec'), module.__dict__)
    ref = archive.read('factory-sectors.binpart')
    cfg = loads(archive.read('release-inputs.json'))
    assert cfg['vsb']==digest(vsb) and cfg['bin']==digest(dsp)
    assert set(cfg['from'])=={digest(x) for x in (BIN60,BIN59,BIN58,previous.BIN57,previous.BIN56,previous.BIN55,previous.PRIOR,base.OLD,stock)}
    assert cfg['profile']=='duplex'
    print('Signed compact installer, configured 2.0.3 + previous versions',digest(vsb),digest(dsp))
qualify.replay.verify_ipl(V60,vsb)

qualify.replay.verify_ipl(pair.service.ROOT.joinpath('official', 'KaossDJ_v0106.vsb').read_bytes(), vsb)
for previous in (BIN60, BIN59, BIN58, stock, previous.BIN57):
    with base.isolated(), qualify.profile(module, dsp, previous):
        sectors = module.DUPLEX_SECTORS
        resolve = partial(module.restore_reference, sector_bytes=ref, sectors=sectors)
        assert resolve(previous) == stock
        altered = bytearray(previous)
        altered[0] ^= 1
        with qualify.replay.tc.assertRaises((RuntimeError, ValueError)):
            resolve(bytes(altered))

        def use_reference(control, vsb, target, factory, allowed, **kwargs):
            return module.install(control, vsb, target, resolve, cfg['from'], **kwargs)

        with patch.object(qualify.replay, 'install', use_reference):
            chip = qualify.replay.OfflineSectorNOR(previous, duplex=True)
            changed = pair.service.differences(dsp, previous)
            assert qualify.replay.operate(chip, vsb, dsp, previous) == len(changed)
            assert set(qualify._erases(chip)) == changed and chip.data == dsp
            writes = chip.mutations
            assert qualify.replay.operate(chip, vsb, dsp, previous) == 0
            assert chip.mutations == writes
            print('PASS upgrade and idempotent retry',digest(previous)[:12],len(changed),flush=True)
            assert qualify.replay.operate(chip, vsb, dsp, previous, restore=True)
            assert chip.data == stock
        print('PASS compact signed helper: input', sha256(previous).hexdigest()[:12],
              'installed sectors', len(changed), 'no-op and exact factory restore')
