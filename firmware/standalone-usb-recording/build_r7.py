"""Link the cross-bank marker decoder and phase-two recovery into R7."""
from argparse import ArgumentParser
from hashlib import sha256
from struct import iter_unpack, pack_into
from pathlib import Path
from tempfile import TemporaryDirectory

from build_master_monitor import START
from build_master_combined import service_layout
from build_provision_diagnostic import GLUE, build_provision_diagnostic
from build_r6 import OUT as PREVIOUS, VSB as PREV_VSB, BIN as PREV_BIN
from check_dsp_master_block_gate import resident_image, DUMP
from check_dsp_trace_observer import assemble
from check_master_resident_startup import read_boot, ROOT, STOCK
from check_master_stage_loader import add_stage
from check_recording import assemble as thumb
from firmware_layout import APP_ADDRESS
from recovery_resident_data import AUTOCAL_SECTORS
from r6_install import APP_SHA as PREV_APP_SHA, SPI_SHA as PREV_SPI_SHA, checked

OUT=PREVIOUS.parent/'KDP8-R7'
VSB='KaossDJ_1.06_KDP8_R7_Master_TEST.vsb'
BIN='KDP8_R7_DSP.bin'


def build(asm):
    before=checked(PREVIOUS/PREV_VSB,PREV_APP_SHA)
    previous=checked(PREVIOUS/PREV_BIN,PREV_SPI_SHA)
    factory=DUMP.read_bytes()
    stock=STOCK.read_bytes()[256:]
    boot=read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')
    previous_layout=service_layout(stock,boot,GLUE+8)
    layout=service_layout(stock,boot,GLUE+8,abort_ready=True)
    stage=layout[1]
    image,sizes=resident_image(factory,asm,rearm=True,autocal=True,diagnostics=True,
                               cross_return=True,release_framer=True)
    target=add_stage(image,stage)
    old,_,_=build_provision_diagnostic(factory,previous,boot,autocal=True,resident=previous_layout)
    new,_,free=build_provision_diagnostic(factory,target,boot,autocal=True,resident=layout)
    app=bytearray(before[256:])
    for i,(left,right) in enumerate(zip(old[256:],new[256:])):
        if left!=right and i not in (14,15):
            assert app[i]==left
            app[i]=right
    code=thumb('master_monitor.S',('R6_RAW_PAGES','R7_FLASH_SIGNATURE'))
    assert b'KDR7' in code and any(lo<=START and START+len(code)<=hi for lo,hi in free)
    app[START-APP_ADDRESS:START-APP_ADDRESS+len(code)]=code
    pack_into('<H',app,14,0)
    pack_into('<H',app,14,-sum(word for word, in iter_unpack('<H',app))&65535)
    assert app[0x7800:0x7c00]==stock[0x7800:0x7c00]
    sectors=tuple(a for a in range(0,len(target),4096) if target[a:a+4096]!=previous[a:a+4096])
    pages=sorted({APP_ADDRESS+i//1024*1024 for i,(a,b) in enumerate(zip(app,before[256:])) if a!=b})
    assert set(sectors)<=set(AUTOCAL_SECTORS)
    vsb=before[:256]+app
    print('R7',sha256(vsb).hexdigest(),sha256(target).hexdigest(),
          'SPI',list(map(hex,sectors)),'MCU',list(map(hex,pages)),'stage',len(stage))
    return vsb,target,stage,layout[2],image,sizes


if __name__=='__main__':
    parser=ArgumentParser()
    parser.add_argument('--assembler',required=True)
    parser.add_argument('--objcopy',required=True)
    parser.add_argument('--export',action='store_true')
    args=parser.parse_args()
    with TemporaryDirectory() as tmp:
        vsb,target,*_=build(lambda s:assemble(s,args.assembler,args.objcopy,Path(tmp)))
    if args.export:
        from r7_install import APP_SHA,SPI_SHA
        assert (sha256(vsb).hexdigest(),sha256(target).hexdigest())==(APP_SHA,SPI_SHA)
        OUT.mkdir(exist_ok=True)
        for name,blob in ((VSB,vsb),(BIN,target)):
            with (OUT/name).open('xb') as file:
                file.write(blob)
