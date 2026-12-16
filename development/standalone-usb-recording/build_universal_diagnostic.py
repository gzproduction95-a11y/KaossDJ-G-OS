"""Build a bounded read-only KDJ6 application from the audited KDJ3 and KDJ5 sources."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from struct import iter_unpack, pack

from build_spi_diagnostic import SETUP_HOOK, diagnostic_layout
from check_boot_preflight import boot_preflight_application
from check_master_installation import PREFLIGHT_VSB, PREFLIGHT_VSB_SHA
from check_mcu_snapshot_layout import END, START, compact_maps
from check_recording import HERE, assemble
from firmware_layout import APP_ADDRESS, thumb_branch

STOCK = HERE.parent/"official/KaossDJ_v0106.vsb"
KDJ3_SOURCE = HERE/"KaossDJ_1.06_Standalone_SPI_Early_Registers_OFFLINE.vsb"


def build():
    stock = STOCK.read_bytes()
    kdj3 = KDJ3_SOURCE.read_bytes()
    base, boot, code = boot_preflight_application(stock,kdj3)
    assert sha256(stock[:256]+base).hexdigest() == PREFLIGHT_VSB_SHA
    assert PREFLIGHT_VSB.read_bytes() == stock[:256]+base
    (handler_address, spi), *_ = diagnostic_layout(stock[256:],standalone=True,registers=True,early_keys=True)
    assert base[SETUP_HOOK-APP_ADDRESS:SETUP_HOOK-APP_ADDRESS+4] == thumb_branch(SETUP_HOOK,handler_address)
    image = bytearray(base)
    cursor = START

    def put(at, data):
        offset = at-APP_ADDRESS
        image[offset:offset+len(data)] = data

    def reserve(data):
        nonlocal cursor
        start = cursor
        cursor += len(data)
        assert cursor <= END
        put(start,data)
        return start

    compact_maps(base,put,reserve)
    reserve(bytes(-cursor % 4))
    spi_address = reserve(spi)
    reserve(bytes(-cursor % 4))
    setup = reserve(assemble("universal_diagnostic_ep0.S",(
        f"KDJ3_HANDLER={spi_address|1:#x}",f"KDJ5_HANDLER={handler_address|1:#x}",
    )))
    put(SETUP_HOOK,thumb_branch(SETUP_HOOK,setup))
    put(0x500e,bytes(2))
    put(0x500e,pack("<H",-sum(n for n, in iter_unpack("<H",image)) & 0xffff))
    entry = 0xc800-APP_ADDRESS
    assert image[entry:entry+1024] == stock[256+entry:256+entry+1024]
    assert len(image) == len(base)
    return stock[:256]+image, boot, code


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    args = parser.parse_args()
    vsb, _, _ = build()
    with args.output.open("xb") as output:
        output.write(vsb)
    print(sha256(vsb).hexdigest(),args.output)
