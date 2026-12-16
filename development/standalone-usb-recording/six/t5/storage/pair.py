"""Pair a T5 build and its T4 rollback using the proven T4 maintenance worker."""

from importlib.util import module_from_spec, spec_from_file_location
from json import loads
from pathlib import Path
from struct import unpack_from
import sys
from unittest.mock import patch
from zipfile import ZipFile

from storage import service

from . import spi


def sectors(target, prior=spi.T4_BIN):
    for image in (target, prior):
        spi.validate(image)
    required = set()
    for image in (target, prior, spi.T4_BIN, service.OLD, service.T1):
        required |= service.differences(service.FACTORY, image)
    addresses = tuple(sorted(required))
    if not 0 < len(addresses) <= service.LIMIT or addresses[0] < 4096:
        raise ValueError(f'T5 maintenance requires {len(addresses)} sectors, capacity {service.LIMIT}')
    return addresses


def _template(vsb):
    """Restore only the maintenance overlay bytes needed by the T4 packer."""
    p = service._ix(service.DIRECTORY)
    end = service._ix(0xf608)
    assert len(vsb) == len(spi.T4_VSB) and vsb[:256] == spi.T4_VSB[:256]
    assert vsb[p:end] == spi.T4_VSB[p:end]
    base = bytearray(vsb)
    base[p:end] = service.T33[p:end]
    for index in range(len(service.SLOTS)):
        address, _, length = unpack_from('<3H', spi.T4_VSB, p + index * 6)
        if length:
            p0 = service._ix(address)
            p1 = p0 + length
            assert vsb[p0:p1] == spi.T4_VSB[p0:p1], hex(address)
            base[p0:p1] = service.T33[p0:p1]
    return bytes(base)


def patch_pair(vsb, target, prior=spi.T4_BIN):
    """Patch T4's maintenance table after applying normal-run changes to the VSB."""
    with patch.object(service, 'sectors', sectors):
        return service.patch(_template(vsb), target, prior)


def rollback_vsb(t5_dsp):
    return patch_pair(spi.T4_VSB, spi.T4_BIN, t5_dsp)


def verify(vsb, target, prior=spi.T4_BIN):
    with patch.object(service, 'sectors', sectors):
        service.verify(vsb, target, prior)


_INSTALL_ORDER = '''    if restore:
        changes = tuple(reversed(changes)) # Invalidate the linked MCU stage first.
'''
_T5_ORDER = '''    arm = 0x80000
    arm_extra = (0x8b000, 0x8c000)
    # Write appended payloads before enabling the longer DSP stream. In a
    # rollback or stock restore, disable the extension before erasing payloads.
    if restore:
        changes = tuple(sorted(changes, key=lambda a: (a != arm, a not in arm_extra, a >= 0x81000, -a)))
    elif target[0x7ffe8:0x7ffea] == b"\\x01\\x10":
        changes = tuple(sorted(changes, key=lambda a: (a == arm, a in arm_extra, a < 0x81000, a)))
    else:
        changes = tuple(sorted(changes, key=lambda a: (a == arm, a)))
'''


def helper_source(original):
    text = original.decode('utf-8')
    assert text.count(_INSTALL_ORDER) == 1
    return text.replace(_INSTALL_ORDER, _T5_ORDER).encode('utf-8')


def package(vsb_path, bin_path, prior_bin_path, *, additional_priors=()):
    """Build the signed updater pair, leaving all existing inputs untouched."""
    v, b, p = map(Path, (vsb_path, bin_path, prior_bin_path))
    target, prior = b.read_bytes(), p.read_bytes()
    verify(v.read_bytes(), target, prior)
    addresses = sectors(target, prior)
    spec = spec_from_file_location('pack_t5_dsp', service.UPDATER/'pack-dsp-release.py')
    mod = module_from_spec(spec)
    with patch.object(sys, 'path', list(sys.path)):
        spec.loader.exec_module(mod)

    extra = '\nDUPLEX_SECTORS = ' + repr(addresses) + '\n'

    class PairedArchive(ZipFile):
        def write(self, filename, arcname=None, *args, **kwargs):
            if arcname == 'recovery_resident_data.py':
                self.writestr(arcname, Path(filename).read_bytes() + extra.encode())
            elif arcname == '__main__.py':
                self.writestr(arcname, helper_source(Path(filename).read_bytes()))
            else:
                super().write(filename, arcname, *args, **kwargs)

    mod.DUPLEX_SECTORS = addresses
    mod.ZipFile = PairedArchive
    sources = [p, service.DUMP]
    for path in map(Path,additional_priors):
        other=path.read_bytes()
        verify(v.read_bytes(),target,other)
        if sectors(target,other)!=addresses:
            raise ValueError("Additional version requires a different maintenance table")
        sources.append(path)
    if prior == spi.T4_BIN and target != spi.T4_BIN:
        sources.extend([next(service.BASE.glob('*.bin')), service.T1_BIN])
    digest = service.sha256(v.read_bytes()).hexdigest()
    service.run(['sh', str(service.UPDATER/'sign-release.sh'), 'paired-recording', digest, str(v.resolve())], check=True)
    mod.package(v.resolve(), b.resolve(), service.DUMP, sources, probe=False, duplex=True)
    with ZipFile(v.with_name('.' + v.name + '.installer.pyz')) as z:
        assert z.testzip() is None and z.read('factory.spi') == service.FACTORY
        assert z.read('recovery_resident_data.py').endswith(extra.encode())
        assert z.read('__main__.py') == helper_source((service.UPDATER/'dsp_gui_install.py').read_bytes())
        assert loads(z.read('release-inputs.json')) == {
            'vsb': digest, 'bin': service.sha256(target).hexdigest(), 'profile': 'duplex',
            'from': [service.sha256(source.read_bytes()).hexdigest() for source in sources],
        }
