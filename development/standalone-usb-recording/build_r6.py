"""Build a diagnostic-only addition to R5, entirely offline."""
from argparse import ArgumentParser
from hashlib import sha256
from struct import iter_unpack, pack_into
from pathlib import Path
from tempfile import TemporaryDirectory
from build_r5 import build as build_previous, OUT as R5, VSB as R5_VSB, BIN as R5_BIN
from build_master_monitor import START
from build_master_combined import service_layout
from build_provision_diagnostic import GLUE, build_provision_diagnostic
from check_dsp_master_block_gate import resident_image, DUMP
from check_master_stage_loader import add_stage
from check_master_resident_startup import read_boot, ROOT
from check_recording import assemble as thumb
from check_dsp_trace_observer import assemble as blackfin
from firmware_layout import APP_ADDRESS
from r5_install import APP_SHA as R5_APP_SHA, SPI_SHA as R5_SPI_SHA, STOCK

OUT = R5.parent / 'KDP8-R6'
VSB = 'KaossDJ_1.06_KDP8_R6_Probe_TEST.vsb'
BIN = 'KDP8_R6_DSP.bin'


def build(assemble):
    before, previous, stage, boot, _, _ = build_previous(assemble)
    assert sha256(before).hexdigest() == R5_APP_SHA and sha256(previous).hexdigest() == R5_SPI_SHA
    assert before == (R5/R5_VSB).read_bytes() and previous == (R5/R5_BIN).read_bytes()
    factory = DUMP.read_bytes()
    image, sizes = resident_image(factory, assemble, rearm=True, autocal=True,
                                  diagnostics=True, cross_return=True, probe=True)
    target = add_stage(image, stage)
    stock = STOCK.read_bytes()[256:]
    boot = read_boot(ROOT/"incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip")
    layout = service_layout(stock, boot, GLUE+8)
    old, _, free = build_provision_diagnostic(factory, previous, boot, autocal=True, resident=layout)
    new, _, _ = build_provision_diagnostic(factory, target, boot, autocal=True, resident=layout)
    app = bytearray(before[256:])
    for i, (left, right) in enumerate(zip(old[256:], new[256:])):
        if left != right and i not in (14,15):
            assert app[i] == left
            app[i] = right
    code = thumb('master_monitor.S',('R6_RAW_PAGES',))
    print('Monitor',len(code),'spare',free)
    assert any(lo<=START and START+len(code)<=hi for lo,hi in free), free
    app[START-APP_ADDRESS:START-APP_ADDRESS+len(code)]=code
    pack_into('<H',app,14,0)
    pack_into('<H',app,14,-sum(w for w, in iter_unpack('<H',app))&65535)
    assert app[0x7800:0x7c00]==stock[0x7800:0x7c00]
    sectors=tuple(a for a in range(0,len(target),4096) if target[a:a+4096]!=previous[a:a+4096])
    vsb=before[:256]+app
    print('R6',sha256(vsb).hexdigest(),sha256(target).hexdigest(),[hex(a) for a in sectors])
    return vsb,target,stage,layout[2],image,sizes


if __name__=='__main__':
    p=ArgumentParser()
    p.add_argument('--assembler',required=True)
    p.add_argument('--objcopy',required=True)
    p.add_argument('--export',action='store_true')
    args=p.parse_args()
    with TemporaryDirectory() as tmp:
        pair=build(lambda s:blackfin(s,args.assembler,args.objcopy,Path(tmp)))[:2]
    if args.export:
        from r6_install import APP_SHA,SPI_SHA
        assert tuple(sha256(i).hexdigest() for i in pair)==(APP_SHA,SPI_SHA)
        OUT.mkdir(exist_ok=True)
        for name, data in zip((VSB,BIN),pair):
            with (OUT/name).open('xb') as file:
                file.write(data)
