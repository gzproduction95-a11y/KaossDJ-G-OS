#!/usr/bin/env python3
"""Export patch instructions and signed installer framing from local inputs."""
from argparse import ArgumentParser
from base64 import b64encode
from json import dumps, loads
from pathlib import Path
from struct import unpack_from
from tempfile import TemporaryDirectory
from subprocess import run
from zipfile import ZipFile, ZIP_STORED, ZIP_DEFLATED

from prepare import VSB, BIN, FACTORY_DSP, FACTORY_VSB, OUTPUTS, digest, verified_input

MIN_MATCH = 24


def b64(data):
    return b64encode(data).decode("ascii")


def patch(source, target):
    """Copy original runs even if they move. Store literals only for edits."""
    index = {}
    for i in range(len(source) - MIN_MATCH + 1):
        index.setdefault(source[i:i + MIN_MATCH], i)
    instructions = []
    literals = bytearray()
    cursor = 0
    while cursor < len(target):
        start = index.get(target[cursor:cursor + MIN_MATCH])
        if target[cursor:cursor + MIN_MATCH] == source[cursor:cursor + MIN_MATCH]:
            start = cursor
        if start is None:
            literals.append(target[cursor])
            cursor += 1
            continue
        if literals:
            for i in range(len(literals) - MIN_MATCH + 1):
                assert bytes(literals[i:i + MIN_MATCH]) not in index
            instructions.append(b64(literals))
            literals.clear()
        count = min(MIN_MATCH, len(target) - cursor)
        while (cursor + count < len(target) and start + count < len(source)
               and target[cursor + count] == source[start + count]):
            count += 1
        instructions.append([start, count])
        cursor += count
    if literals:
        instructions.append(b64(literals))
    return instructions


def package(factory_vsb, original, output, signing_tool, signing_key):
    vsb = verified_input(factory_vsb, 45312, FACTORY_VSB)
    vsb_name = f".{VSB}"
    metadata = original / "kantrol.app/Contents/Resources/ReleaseMetadata"
    original_helper = metadata / f"{vsb_name}.installer.pyz"
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        helper = root / original_helper.name
        with ZipFile(original_helper) as archive, ZipFile(helper, "w", compression=ZIP_DEFLATED) as dest:
            assert archive.testzip() is None
            dsp = archive.read("factory.spi")
            assert digest(dsp) == FACTORY_DSP
            for entry in archive.infolist():
                # STORED has a fixed-size opening that is filled on the user's Mac.
                method = ZIP_STORED if entry.filename == "factory.spi" else ZIP_DEFLATED
                dest.writestr(entry.filename, archive.read(entry), compress_type=method)
        with ZipFile(helper) as archive:
            entry = archive.getinfo("factory.spi")
        full = helper.read_bytes()
        namesize, extrasize = unpack_from("<HH", full, entry.header_offset + 26)
        start = entry.header_offset + 30 + namesize + extrasize
        end = start + len(dsp)
        assert full[start:end] == dsp

        images = {}
        for name, factory in ((VSB, vsb), (BIN, dsp)):
            size, expected = OUTPUTS[name]
            image = verified_input(original / name, size, expected)
            (root / name).write_bytes(image)
            images[name] = patch(factory, image)
        mcu = (metadata / f"{vsb_name}.release.json").read_bytes()
        (root / f"{vsb_name}.release.json").write_bytes(mcu)
        run([str(signing_tool), str(signing_key), str(root / VSB), str(root / BIN)], check=True)
        manifest = (root / f"{vsb_name}.dsp.json").read_bytes()
        assert loads(manifest)["installerSHA256"] == digest(full)
        report = {"images": images, "helper_parts": [b64(full[:start]), b64(full[end:])],
                  "vsb_manifest": b64(mcu), "dsp_manifest": b64(manifest)}
        with output.open("x") as file:
            file.write(dumps(report, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    for name in ("factory_vsb", "local_release_dir", "output", "signing_tool", "signing_key"):
        p.add_argument(name, type=Path)
    a = p.parse_args()
    package(a.factory_vsb, a.local_release_dir, a.output, a.signing_tool, a.signing_key)
