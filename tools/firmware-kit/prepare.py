#!/usr/bin/env python3
"""Regenerate KaossDJ-G images from verified local inputs. Does not open USB."""

from argparse import ArgumentParser
from base64 import b64decode
from hashlib import sha256
from json import loads
from pathlib import Path
from tempfile import TemporaryDirectory
import os

VSB = "KaossDJ_1.06_DualDeck_T58.vsb"
BIN = "DualDeck_T58_DSP.bin"
FACTORY_VSB = "a15e48a3926e47bcb90dae2f6b2657a8adde3b102c687e0efabbba115156a2e5"
FACTORY_DSP = "efc8c62bd4dec34561f5abf87ceaa9c6a5e722b646eb52692f507184c2ae0a45"
OUTPUTS = {
    VSB: (45312, "e201b221e21bbdbfc710c4175020133aab53118ff5bdaad00463b10693bb6176"),
    BIN: (983040, "27ad846b8b5cf89fba6e7b9799bfa9256429a3a9878b1c2867cbb60fc7819883"),
}


def digest(data):
    return sha256(data).hexdigest()


def verified_input(path, size, expected):
    with path.open("rb") as file:
        data = file.read(size + 1)
    if len(data) != size or digest(data) != expected:
        raise ValueError(f"{path.name} 与所需原厂文件不符 / unexpected factory input: {path.name}")
    return data


def rebuild(ops, source, size):
    data = bytearray()
    for op in ops:
        if isinstance(op, str):
            data.extend(b64decode(op, validate=True))
        else:
            start, count = op
            if type(start) is not int or type(count) is not int or start < 0 or count < 1 or start + count > len(source):
                raise ValueError("Invalid patch copy range")
            data.extend(source[start:start + count])
        if len(data) > size:
            raise ValueError("Patch output is too large")
    if len(data) != size:
        raise ValueError("Incomplete patch output")
    return bytes(data)


def prepare(stock_vsb, stock_dsp, kit, destination):
    vsb = verified_input(stock_vsb, 45312, FACTORY_VSB)
    dsp = verified_input(stock_dsp, 983040, FACTORY_DSP)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"Already exists: {destination}")
    patch = loads(kit.read_text())
    inputs = {VSB: vsb, BIN: dsp}
    data = {}
    for name, (size, expected) in OUTPUTS.items():
        result = rebuild(patch["images"][name], inputs[name], size)
        if digest(result) != expected:
            raise ValueError(f"Output verification failed: {name}")
        data[name] = result

    prefix, suffix = [b64decode(part, validate=True) for part in patch["helper_parts"]]
    helper = prefix + dsp + suffix
    manifest = b64decode(patch["dsp_manifest"], validate=True)
    ticket = loads(manifest)
    if (ticket["installerSHA256"] != digest(helper) or ticket["binName"] != BIN
            or ticket["binSHA256"] != OUTPUTS[BIN][1] or ticket["vsbSHA256"] != OUTPUTS[VSB][1]):
        raise ValueError("Installer and paired manifest do not match")
    data[f".{VSB}.installer.pyz"] = helper
    data[f".{VSB}.dsp.json"] = manifest
    data[f".{VSB}.release.json"] = b64decode(patch["vsb_manifest"], validate=True)
    with TemporaryDirectory(dir=destination.parent, prefix=".kaossdj-prepare-") as temporary:
        root = Path(temporary) / "firmware"
        root.mkdir(mode=0o700)
        for name, contents in data.items():
            (root / name).write_bytes(contents)
        # Reserve the name first so another process cannot be overwritten.
        destination.mkdir(mode=0o700)
        try:
            os.replace(root, destination)
        except BaseException:
            destination.rmdir()
            raise


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("factory_vsb", type=Path)
    parser.add_argument("factory_dsp", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--kit", type=Path, default=Path(__file__).with_name("KaossDJ-G-2.0.1-patch.json"))
    args = parser.parse_args()
    try:
        prepare(args.factory_vsb, args.factory_dsp, args.kit, args.output)
    except (ValueError, KeyError, OSError) as exc:
        parser.exit(1, f"{exc}\n")
    print(f"镜像已生成并校验 / Firmware generated and verified: {args.output}")


if __name__ == "__main__":
    main()
