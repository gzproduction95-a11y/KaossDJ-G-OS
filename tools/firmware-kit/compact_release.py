#!/usr/bin/env python3
"""Repackage the signed release without a complete factory SPI image."""

from argparse import ArgumentParser
from ast import literal_eval
from hashlib import sha256
from json import loads
from pathlib import Path
from shutil import copy2
from subprocess import run
from zipfile import ZIP_DEFLATED, ZipFile

from prepare import BIN, FACTORY_DSP, OUTPUTS, VSB

REPO = Path(__file__).resolve().parents[2]
INSTALLER = REPO / "development/modern-updater/dsp_gui_install.py"


def main():
    p = ArgumentParser(description=__doc__)
    for name in ("local_release_dir", "output_dir", "signing_tool", "signing_key"):
        p.add_argument(name, type=Path)
    args = p.parse_args()
    name = f".{VSB}"
    metadata = args.local_release_dir / "kantrol.app/Contents/Resources/ReleaseMetadata"
    output = args.output_dir
    output.mkdir(exist_ok=False)
    for key, (size, expected) in OUTPUTS.items():
        src = args.local_release_dir / key
        data = src.read_bytes()
        if len(data) != size or sha256(data).hexdigest() != expected:
            raise ValueError(f"Unexpected firmware: {src.name}")
        copy2(src, output / key)
    copy2(metadata / (name + ".release.json"), output / (name + ".release.json"))

    with ZipFile(metadata / (name + ".installer.pyz")) as old:
        factory = old.read("factory.spi")
        if sha256(factory).hexdigest() != FACTORY_DSP:
            raise ValueError("Unexpected factory reference")
        data_module = old.read("recovery_resident_data.py").decode()
        line = [s for s in data_module.splitlines() if s.startswith("DUPLEX_SECTORS = ")][-1]
        sectors = literal_eval(line.partition(" = ")[2])
        if tuple(sorted(set(sectors))) != sectors or not all(type(a) is int and a % 4096 == 0 and 4096 <= a < len(factory) for a in sectors):
            raise ValueError("Unexpected sector map")
        config = loads(old.read("release-inputs.json"))
        assert config["profile"] == "duplex" and FACTORY_DSP in config["from"]

        # Preserve the T5 sector order tested with the signed legacy helper.
        stock_line = "    if restore:\n        changes = tuple(reversed(changes)) # Invalidate the linked MCU stage first.\n"
        start_anchor = "    arm = 0x80000\n"
        end_anchor = "    steps = []\n"
        signed_source = old.read("__main__.py").decode()
        order = signed_source[signed_source.index(start_anchor):signed_source.index(end_anchor)]
        source = INSTALLER.read_text()
        assert source.count(stock_line) == 1
        with ZipFile(output / (name + ".installer.pyz"), "x", compression=ZIP_DEFLATED) as archive:
            for member in old.namelist():
                if member not in ("factory.spi", "__main__.py"):
                    archive.writestr(member, old.read(member))
            archive.writestr("factory-sectors.binpart", b"".join(factory[a:a + 4096] for a in sectors))
            archive.writestr("__main__.py", source.replace(stock_line, order))
    run([str(args.signing_tool.resolve()), str(args.signing_key.resolve()), str((output / VSB).resolve()),
         str((output / BIN).resolve())], check=True)
    print(f"Signed paired release. Factory reference limited to {len(sectors)} service sectors.")


if __name__ == "__main__":
    main()
