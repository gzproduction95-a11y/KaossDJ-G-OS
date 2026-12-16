"""Link one KDP8 application. Normal recording and A+B servicing are mutually exclusive."""
from struct import iter_unpack, pack, pack_into
from build_dual_diagnostic import BRIDGE, STORAGE_LOOP
from build_spi_diagnostic import (EARLY_KEYS_HOOK, FLASH_TEST_HOOK, CONFIG_HOOK, SETUP_HOOK,
                                  USB_CONFIG, diagnostic_layout, standalone_chord)
from check_master_resident_startup import AUTO_DELAY, STOCK, build_resident
from check_master_stage_loader import add_stage
from check_mcu_snapshot_layout import START, END, compact_maps
from check_recording import assemble
from firmware_layout import APP_ADDRESS, USB_CODE, thumb_branch


def service_layout(stock, ipl, poll, *, abort_ready=False, prepared=None):
    app, stage, _ = build_resident(stock, ipl, delay=AUTO_DELAY,abort_ready=abort_ready,prepared=prepared)
    body = bytearray(app)
    cursor = START
    assert app[START-APP_ADDRESS:END-APP_ADDRESS] == stock[START-APP_ADDRESS:END-APP_ADDRESS]

    def put(at, data):
        ix = at-APP_ADDRESS
        assert body[ix:ix+len(data)] == app[ix:ix+len(data)]
        body[ix:ix+len(data)] = data

    def reserve(data):
        nonlocal cursor
        at = cursor
        cursor += len(data)
        assert cursor <= END, hex(cursor)
        put(at,data)
        return at

    compact_maps(stock,put,reserve)
    reserve(bytes(-cursor % 4))
    (_, spi), (_, code), *_ = diagnostic_layout(stock, standalone=True, registers=True, early_keys=True)
    spi_at = reserve(spi)
    boot = reserve(code)
    keys = cursor
    profile = BRIDGE+12-len(USB_CONFIG)-2
    opts = ("EARLY_SPI_KEYS", "STANDALONE_CONFIG_OFFSET=0x3c",
            f"STANDALONE_SPI_CHORD={standalone_chord(stock):#x}", f"STANDALONE_SPI_BOOT={boot|1:#x}",
            f"STANDALONE_SPI_PROFILE={profile:#x}", f"RECORD_CONFIGURATION={USB_CODE+0x81:#x}")
    reserve(assemble("spi_standalone_hooks.S",opts))
    assert cursor <= profile, (hex(cursor),hex(profile))
    put(profile, USB_CONFIG)
    cursor = STORAGE_LOOP+4
    preflight = reserve(assemble("sfdp_preflight_ep0.S",(f"HANDLER_ADDRESS={cursor:#x}", "BOOT_PREFLIGHT")))
    read = reserve(assemble("universal_diagnostic_ep0.S",(
        f"KDJ3_HANDLER={spi_at|1:#x}",f"KDJ5_HANDLER={preflight|1:#x}")))
    for at, dest in ((BRIDGE+12,read),(STORAGE_LOOP,poll),(EARLY_KEYS_HOOK,keys),
                     (CONFIG_HOOK,keys+0x3c),(FLASH_TEST_HOOK,boot+0x34)):
        put(at,thumb_branch(at,dest))
    assert app[SETUP_HOOK-APP_ADDRESS:SETUP_HOOK-APP_ADDRESS+4] == thumb_branch(SETUP_HOOK, USB_CODE)
    return bytes(body), stage, boot, code, ((cursor+3)&~3,END&~3)


def build_combined(factory,dsp,ipl):
    from build_provision_diagnostic import GLUE, build_provision_diagnostic
    app, stage, boot, code, tail = service_layout(STOCK.read_bytes()[256:],ipl,GLUE+8)
    target = add_stage(dsp,stage)
    vsb, saved, free = build_provision_diagnostic(factory,target,ipl,autocal=True,
                                                resident=(app,stage,boot,code,tail))
    assert saved == stage and not sum(w for w, in iter_unpack("<H",vsb[256:])) % 65536
    assert vsb[256+0xc800-APP_ADDRESS:256+0xcc00-APP_ADDRESS] == STOCK.read_bytes()[256+0xc800-APP_ADDRESS:256+0xcc00-APP_ADDRESS]
    return vsb, target, stage, boot


if __name__ == '__main__':
    from argparse import ArgumentParser
    from hashlib import sha256
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from check_dsp_master_block_gate import resident_image,DUMP
    from check_dsp_trace_observer import assemble as bfin
    from check_master_resident_startup import ROOT,read_boot
    from master_mac import VSB,TARGET,VSB_SHA,TARGET_SHA
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    parser.add_argument('--assembler',type=Path,required=True)
    parser.add_argument('--objcopy',type=Path,required=True)
    args = parser.parse_args()
    factory = DUMP.read_bytes()
    ipl = read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')
    with TemporaryDirectory() as tmp:
        def asm(text):
            return bfin(text,args.assembler,args.objcopy,Path(tmp))
        dsp,_ = resident_image(factory,asm,rearm=True,autocal=True)
    app,target,_,_ = build_combined(factory,dsp,ipl)
    products = ((VSB,app,VSB_SHA),(TARGET,target,TARGET_SHA))
    if any(sha256(data).hexdigest()!=digest for name,data,digest in products):
        raise ValueError('Build differs from tested pair')
    args.directory.mkdir(exist_ok=True)
    for name,data,digest in products:
        with (args.directory/name).open('xb') as f:
            f.write(data)
        print(digest,name)
