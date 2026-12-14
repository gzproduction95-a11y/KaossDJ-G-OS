"""R8 keeps the R7 bridge, with a DSP tap before the Master knob and a service display."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from struct import iter_unpack, pack, pack_into
from tempfile import TemporaryDirectory

from build_r7 import OUT as PREVIOUS, VSB as PREV_VSB, BIN as PREV_BIN
from r7_install import APP_SHA as PREV_APP_SHA, SPI_SHA as PREV_SPI_SHA, checked
from build_master_combined import service_layout
from build_provision_diagnostic import GLUE, build_provision_diagnostic
from check_dsp_master_block_gate import resident_image, DUMP
from check_dsp_trace_observer import assemble
from check_master_resident_startup import ROOT, STOCK, read_boot
from check_master_stage_loader import add_stage, STAGE_SECTOR
from check_recording import assemble as thumb
from firmware_layout import APP_ADDRESS, USB_CODE

OUT=PREVIOUS.parent/'KDP8-R8'
VSB='KaossDJ_1.06_KDP8_R8_PreMaster_TEST.vsb'
BIN='KDP8_R8_DSP.bin'


def build(asm):
    prior=checked(PREVIOUS/PREV_VSB,PREV_APP_SHA)
    previous=checked(PREVIOUS/PREV_BIN,PREV_SPI_SHA)
    original=DUMP.read_bytes()
    stock=STOCK.read_bytes()[256:]
    ipl=read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')
    layout=service_layout(stock,ipl,GLUE+8,abort_ready=True)
    stage=layout[1]
    image,sizes=resident_image(original,asm,rearm=True,autocal=True,diagnostics=True,
                               cross_return=True,release_framer=True,pre_master=True)
    target=add_stage(image,stage)
    assert target[STAGE_SECTOR:STAGE_SECTOR+4096]==previous[STAGE_SECTOR:STAGE_SECTOR+4096]
    changes={a for a in range(0,len(target),4096) if target[a:a+4096]!=previous[a:a+4096]}
    assert changes=={0x1c000,0x70000}
    base,_,free=build_provision_diagnostic(original,target,ipl,autocal=True,
                                           resident=layout,service_screen=True)
    app=bytearray(base[256:])
    assert len(free)==1
    lo,hi=free[0]
    address=(lo+3)&~3
    monitor=thumb('master_monitor.S',('R6_RAW_PAGES','R7_FLASH_SIGNATURE','R8_COMPACT_PAGES',
                                      f'MONITOR_ADDRESS={address:#x}'))
    print('Service screen and USB monitor', hex(address),len(monitor),'limit',hex(hi))
    assert address+len(monitor)<=hi and b'KDR8' in monitor
    app[address-APP_ADDRESS:address-APP_ADDRESS+len(monitor)]=monitor
    a=GLUE-APP_ADDRESS
    literal=pack('<I',USB_CODE|1)
    assert app[a:a+168].count(literal)==1
    loc=app.index(literal,a,a+168)
    pack_into('<I',app,loc,address|1)
    pack_into('<H',app,14,0)
    pack_into('<H',app,14,-sum(v for v, in iter_unpack('<H',app))&65535)
    assert app[0x7800:0x7c00]==prior[256+0x7800:256+0x7c00]==stock[0x7800:0x7c00]
    vsb=prior[:256]+app
    pages={APP_ADDRESS+i//1024*1024 for i,(a,b) in enumerate(zip(prior[256:],app)) if a!=b}
    print('R8',sha256(vsb).hexdigest(),sha256(target).hexdigest(),
          'MCU',sorted(map(hex,pages)),'SPI',sorted(map(hex,changes)))
    return vsb,target,stage,layout[2],image,sizes


if __name__=='__main__':
    p=ArgumentParser()
    p.add_argument('--assembler',required=True)
    p.add_argument('--objcopy',required=True)
    p.add_argument('--export',action='store_true')
    args=p.parse_args()
    with TemporaryDirectory() as tmp:
        vsb,target,*_=build(lambda s:assemble(s,args.assembler,args.objcopy,Path(tmp)))
    if args.export:
        from r8_install import APP_SHA,SPI_SHA
        assert (sha256(vsb).hexdigest(),sha256(target).hexdigest())==(APP_SHA,SPI_SHA)
        OUT.mkdir(exist_ok=True)
        for name,blob in ((VSB,vsb),(BIN,target)):
            with (OUT/name).open('xb') as file:
                file.write(blob)
