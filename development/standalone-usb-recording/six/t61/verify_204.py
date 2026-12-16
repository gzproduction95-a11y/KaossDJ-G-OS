"""Verify the public 2.0.4 macOS ZIP and file selection without opening USB."""
from argparse import ArgumentParser
from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
from shutil import copytree
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

HOME = Path(__file__).resolve().parent
PUBLIC = HOME.parents[3]
NAME = 'KaossDJ-G-2.0.4'
VSB = 'KaossDJ-G_OS204.vsb'
BIN = 'KaossDJ-G_DS204.bin'
GUIDE = NAME + '-User-Guide.pdf'
META = Path('kaossdj-kantrol.app/Contents/Resources/ReleaseMetadata')
ZIP_SHA = 'eb49923e7217108d32243b6246b046d7801f025da8e2f7451a4507d6966948d4'
OLD_SHA = '2310feea699ad0d9ff63dd4b83d212288fd0802a00de3b9b829b74531c81f47b'


def call(*args):
    subprocess.run(args, check=True)


def check(root, tmp, old_bin):
    app=root/'kaossdj-kantrol.app'
    product=app.stem
    res=app/'Contents/Resources'
    info=plistlib.loads((app/'Contents/Info.plist').read_bytes())
    for k in ('CFBundleName','CFBundleDisplayName','CFBundleExecutable'):
        assert info[k]==product,k
    assert info['CFBundleIdentifier']=='local.kaossdj.studio'
    assert info['CFBundleVersion']=='15'
    for language in ('en','zh-Hans'):
        strings=res/(language+'.lproj')/'InfoPlist.strings'
        local=plistlib.loads(subprocess.check_output(['plutil','-convert','xml1','-o','-',strings]))
        assert local['CFBundleName']==local['CFBundleDisplayName']==product
    assert json.loads((res/'English.json').read_text())['退出 '+product]=='Quit '+product
    assert product in (root/'Installation.md').read_text()
    assert (root/GUIDE).read_bytes().startswith(b'%PDF')
    print('PASS both localizations, menu and app identity', product)
    helper=next((root/META).glob('.*.installer.pyz'))
    call('codesign','--verify','--strict','--all-architectures',app)
    call('lipo',app/'Contents/MacOS/kaossdj-kantrol','-verify_arch','arm64','x86_64')
    assert os.access(app/'Contents/MacOS/kaossdj-kantrol', os.X_OK)
    call('/usr/bin/python3','-IB',helper,'check',root/VSB,root/BIN)
    assert len(list((root/META).iterdir()))==3
    with ZipFile(helper) as job:
        assert job.testzip() is None and 'factory.spi' not in job.namelist()
        assert not any(s.endswith(('.vsb','.bin','.key')) for s in job.namelist())
    # Resolve signatures in Bundle.main, with no sidecars beside the images.
    probe=tmp/'VerifyBundle.app'
    copytree(app,probe)
    exe=probe/'Contents/MacOS/VerifyBundle'
    call('/usr/libexec/PlistBuddy','-c','Set :CFBundleExecutable VerifyBundle',probe/'Contents/Info.plist')
    src=PUBLIC/'development/modern-updater/source'
    call('xcrun','swiftc','-parse-as-library','-module-cache-path',tmp/'cache',
        *(src/f for f in ('UpdateProtocol.swift','FirmwareFiles.swift','DSPInstall.swift','FlashPlan.swift')),
        HOME/'VerifyBundle.swift','-o',exe)
    call(exe,root,old_bin)

def verify(archive, old_bin):
    if not __debug__:
        raise RuntimeError("Run verification without -O")
    with TemporaryDirectory() as folder:
        tmp = Path(folder)
        local = tmp / "release.zip"
        local.write_bytes(archive.read_bytes())
        if sha256(local.read_bytes()).hexdigest() != ZIP_SHA:
            raise ValueError("Unexpected ZIP digest")
        if sha256(old_bin.read_bytes()).hexdigest() != OLD_SHA:
            raise ValueError("Expected the 2.0.3 BIN for the mismatch test")
        call("ditto", "-x", "-k", local, tmp / "unpacked")
        root = tmp / "unpacked" / NAME
        assert {f.name for f in root.iterdir()} == {
            VSB, BIN, GUIDE, "Installation.md", "kaossdj-kantrol.app"}
        for name in (GUIDE, "Installation.md"):
            assert (root / name).read_bytes() == (PUBLIC / "docs" / name).read_bytes()
        check(root, tmp, old_bin.resolve())
        print("PASS", NAME, ZIP_SHA)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("old_bin", type=Path, help="KaossDJ-G_DS203.bin")
    args = parser.parse_args()
    verify(args.archive, args.old_bin)
