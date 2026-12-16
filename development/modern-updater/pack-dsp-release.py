"""Build the signed, external installer for a verified VSB and DSP pair."""
from argparse import ArgumentParser
from hashlib import sha256
from json import dumps
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile
import sys


HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / 'standalone-usb-recording'
sys.path.insert(0, str(SOURCE))
from recovery_session import verify_backup
from recovery_resident_data import AUTOCAL_SECTORS, DUPLEX_SECTORS, PROBE_SECTORS


def digest(data):
    return sha256(data).hexdigest()


def package(vsb, target, factory_path, baseline_paths, *, probe, duplex=False):
    factory = factory_path.read_bytes()
    verify_backup(factory)
    target_data = target.read_bytes()
    if len(target_data) != len(factory):
        raise ValueError('DSP 镜像长度与参考不符。')
    sectors = DUPLEX_SECTORS if duplex else PROBE_SECTORS if probe else AUTOCAL_SECTORS
    baselines = [path.read_bytes() for path in baseline_paths]
    for before in [factory, *baselines]:
        if len(before) != len(factory) or any(
            before[a:a+4096] != target_data[a:a+4096]
            for a in range(0, len(factory), 4096) if a not in sectors
        ):
            raise ValueError('目标镜像或起点的差异超出维护模式已实现的范围。')
    profile = 'duplex' if duplex else 'probe' if probe else 'autocal'
    config = {'vsb': digest(vsb.read_bytes()), 'bin': digest(target_data), 'profile': profile,
              'from': [digest(before) for before in baselines]}
    helper = vsb.with_name('.' + vsb.name + '.installer.pyz')
    if helper.exists() or vsb.with_name('.' + vsb.name + '.dsp.json').exists():
        raise FileExistsError('这个目录已有 DSP 外部发布文件。')
    with TemporaryDirectory() as directory:
        work = Path(directory)
        build = work / 'sign-dsp'
        run(['xcrun', 'swiftc', '-parse-as-library', '-module-cache-path', str(work / 'cache'),
             *(str(HERE / 'source' / name) for name in (
                 'UpdateProtocol.swift', 'FirmwareFiles.swift', 'DSPInstall.swift', 'SignDSPRelease.swift')),
             '-o', str(build)], check=True)
        with ZipFile(helper, mode='x', compression=ZIP_DEFLATED) as archive:
            archive.write(HERE / 'dsp_gui_install.py', '__main__.py')
            archive.writestr('factory.spi', factory)
            archive.writestr('release-inputs.json', dumps(config))
            for module in ('boot_preflight', 'offline_spi_nor', 'provision_mac', 'provision_session',
                           'read_spi_diagnostic', 'recovery_resident_data', 'recovery_session',
                           'sfdp_preflight', 'universal_diagnostic'):
                archive.write(SOURCE / (module + '.py'), module + '.py')
        run([str(build), str(HERE / '.release-signing/ed25519.key'), str(vsb), str(target)], check=True)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('vsb', type=Path)
    p.add_argument('bin', type=Path)
    p.add_argument('--factory', type=Path, required=True)
    p.add_argument('--from', dest='baseline', type=Path, action='append', required=True)
    modes = p.add_mutually_exclusive_group()
    modes.add_argument('--probe', action='store_true')
    modes.add_argument('--duplex', action='store_true')
    args = p.parse_args()
    package(args.vsb.resolve(), args.bin.resolve(), args.factory, args.baseline,
            probe=args.probe, duplex=args.duplex)
