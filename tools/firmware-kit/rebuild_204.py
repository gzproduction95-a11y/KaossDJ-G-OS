#!/usr/bin/env python3
"""Rebuild 2.0.4 using the released 2.0.1 images and Blackfin sources. No USB."""

from argparse import ArgumentParser
from functools import reduce
from hashlib import sha256
from operator import xor
from pathlib import Path
from struct import pack, pack_into
from subprocess import CalledProcessError, run
import sys
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile
from zlib import crc32

from prepare import OUTPUTS, VSB, BIN, verified_input

SIX = Path(__file__).resolve().parents[2] / "development/standalone-usb-recording/six"
sys.path[:0] = [str(SIX), str(SIX.parent)]
from inspect_spi_dump import factory_word_sum
from t5.engine import isr
from t5.panel.dsp import controller
from t54 import history
from t59.dispatch59 import dispatch_source

BASE_ZIP = "7c1d70a782f99233619b24c88f1bcdc23afa84e6c048875b0f2a867775dd2006"
EXPECTED = {
    202: ("378bbead85e117c37b83ec6eda17a64eb99203b35054ea5607ea3a90768d6215",
          "94bf56d3a7c59a5b6815429e88ec9ba96835bfbcf0e0c0db20bfef2bd77c00e5"),
    203: ("24a2191cf804e90245600b0054843ae4b25844279715f342068525675cf611cc",
          "2310feea699ad0d9ff63dd4b83d212288fd0802a00de3b9b829b74531c81f47b"),
    204: ("32e2a273db4b60208cbcc4441fd3fb69a6d7c70970b943689170f454f53894d0",
          "020a5834d0df1d59feb387a7c0b687f3e935204691f17f8ec65331ba49bd98a5"),
}


def read_base(path):
    if path.is_dir():
        return [verified_input(path / name, *OUTPUTS[name]) for name in (VSB, BIN)]
    if sha256(path.read_bytes()).hexdigest() != BASE_ZIP:
        raise ValueError("Expected the original 2.0.1 macOS release ZIP")
    with ZipFile(path) as archive:
        return [archive.read("KaossDJ-G-2.0.1/" + name) for name in (VSB, BIN)]


def record(flags, address, length):
    header = bytearray(pack("<4I", 0xad000000 | flags, address, length, 0))
    header[2] = reduce(xor, header)
    return header


def rebuild(vsb, dsp, tools, version):
    def assemble(source):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            src, obj, raw = (root / name for name in ("input.S", "input.o", "text.bin"))
            src.write_text(source)
            run([tools / "as-new", "-o", obj, src], check=True)
            run([tools / "objcopy", "-j", ".text", "-O", "binary", obj, raw], check=True)
            return raw.read_bytes()

    # T5.9 updates audio dispatch. T6.0 and T6.1 replace the following
    # effect controller. Keep the exact history routine from the full build.
    dispatch = assemble(dispatch_source(isr, history))
    revision = {202: "t58", 203: "t60", 204: "t61"}[version]
    source = (SIX / revision / "controller.S").read_text()
    program = controller.assemble(0xe79100, source=source + history.primer() + "\n.balign 4\n",
                                  assembler=assemble)
    if len(dispatch) != 200 or len(program.payload) > 0x82000 - 0x81108 - 16:
        raise ValueError("Unexpected DSP record size")
    image = bytearray(dsp)
    image[0x81030:0x810f8] = dispatch
    body = (record(1, program.base, len(program.payload)) + program.payload
            + record(0x8001, 0xffa00000, 0))
    image[0x810f8:0x82000] = body.ljust(0x82000 - 0x810f8, b"\xff")
    pack_into("<H", image, 0x7fffe, 0)
    pack_into("<H", image, 0x7fffe, -factory_word_sum(image) & 0xffff)

    mcu = bytearray(vsb)
    for pos, address in ((0x8f18, 0x7f000), (0x8f28, 0x81000)):
        pack_into("<I", mcu, pos, crc32(image[address:address + 4096]))
    pack_into("<H", mcu, 270, 0)
    pack_into("<H", mcu, 270, -factory_word_sum(mcu[256:]) & 0xffff)
    hashes = tuple(sha256(b).hexdigest() for b in (mcu, image))
    if hashes != EXPECTED[version]:
        raise ValueError(f"Build {version} differs from the reference pair: {hashes}")
    return {f"KaossDJ-G_OS{version}.vsb": mcu, f"KaossDJ-G_DS{version}.bin": image}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path, help="2.0.1 macOS ZIP or folder with its VSB and BIN")
    parser.add_argument("output", type=Path, help="new directory")
    parser.add_argument("--tools", type=Path, default=SIX / "t51/work/tools",
                        help="directory with Blackfin as-new and objcopy")
    parser.add_argument("--version", type=int, default=204, choices=EXPECTED)
    args = parser.parse_args()
    try:
        vsb, dsp = read_base(args.base)
        files = rebuild(vsb, dsp, args.tools, args.version)
        args.output.mkdir(mode=0o700)
        for name, data in files.items():
            with (args.output / name).open("xb") as dest:
                dest.write(data)
            print(sha256(data).hexdigest(), name)
    except (ValueError, KeyError, OSError, BadZipFile, CalledProcessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
