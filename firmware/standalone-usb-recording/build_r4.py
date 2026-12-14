"""R4 adds DSP rejection reports and a new fixed update manifest. No hardware I/O."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from struct import pack,pack_into,iter_unpack

from build_master_monitor import build as baseline, ROOT, STOCK
from check_dsp_master_block_gate import resident_image, DUMP
from check_dsp_trace_observer import assemble
from check_master_stage_loader import add_stage

from master_mac import MONITOR_SHA

OUT=ROOT/'固件交付/KDP8-R4'
VSB='KaossDJ_1.06_KDP8_R4_DSP_TEST.vsb'
BIN='KDP8_R4_DSP.bin'


def build(asm, *, cross_return=False):
    r3,old,stage,boot=baseline()
    assert sha256(r3).hexdigest()==MONITOR_SHA
    factory=DUMP.read_bytes()
    before,_=resident_image(factory,asm,rearm=True,autocal=True)
    assert add_stage(before,stage)==old
    dsp,sizes=resident_image(factory,asm,rearm=True,autocal=True,diagnostics=True,cross_return=cross_return)
    target=add_stage(dsp,stage)
    changed={i for i in range(0,len(old),4096) if old[i:i+4096]!=target[i:i+4096]}
    expected={0x12000,0x13000,0x1a000,0x1f000,0x70000}
    if cross_return:
        expected.add(0x1c000)
    assert changed==expected,changed
    from build_provision_diagnostic import GLUE,build_provision_diagnostic
    from build_master_combined import service_layout
    from check_master_resident_startup import read_boot
    from master_mac import VSB_SHA
    ipl=read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')
    layout=service_layout(STOCK.read_bytes()[256:],ipl,GLUE+8)
    def link(data):
        return build_provision_diagnostic(factory,data,ipl,autocal=True,resident=layout)[0]
    prev,updated=link(old),link(target)
    assert sha256(prev).hexdigest()==VSB_SHA
    app=bytearray(r3[256:])
    for i,(a,b) in enumerate(zip(prev[256:],updated[256:])):
        if a!=b and i not in (14,15):
            assert app[i]==a
            app[i]=b
    assert app.count(b'KDR3')==1
    signature=app.index(b'KDR3')
    app[signature:signature+4]=b'KDR5' if cross_return else b'KDR4'
    pack_into('<H',app,14,0)
    pack_into('<H',app,14,-sum(x for x, in iter_unpack('<H',app))&65535)
    vsb=r3[:256]+app
    assert not sum(x for x, in iter_unpack('<H',app))%65536
    pages={0x5000+i//1024*1024 for i,(a,b) in enumerate(zip(app,r3[256:])) if a!=b}
    assert app[0x7800:0x7c00]==STOCK.read_bytes()[256+0x7800:256+0x7c00]
    print('MCU pages from R3:',sorted(map(hex,pages)), 'DSP changes:',sorted(map(hex,changed)))
    print('VSB',sha256(vsb).hexdigest(),'SPI',sha256(target).hexdigest())
    return vsb,target,stage,boot,dsp,sizes


if __name__=='__main__':
    parser=ArgumentParser()
    parser.add_argument('--assembler',required=True)
    parser.add_argument('--objcopy',required=True)
    parser.add_argument('--export',action='store_true')
    args=parser.parse_args()
    with TemporaryDirectory() as tmp:
        pair=build(lambda src:assemble(src,args.assembler,args.objcopy,Path(tmp)))[:2]
    if args.export:
        from r4_install import APP_SHA,SPI_SHA
        if tuple(sha256(x).hexdigest() for x in pair)!=(APP_SHA,SPI_SHA):
            raise ValueError('R4 build identity mismatch')
        OUT.mkdir(exist_ok=True)
        for name,data in zip((VSB,BIN),pair):
            with (OUT/name).open('xb') as f:
                f.write(data)
