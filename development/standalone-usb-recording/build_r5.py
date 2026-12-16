"""R5 uses SPORT0 for Deck A's return, preserving the SPORT1 ADC and Master link."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from build_r4 import ROOT, STOCK, build as link
from check_dsp_trace_observer import assemble
from r4_install import SPI_SHA as PREV_SPI, APP_SHA as PREV_APP, BIN as PREV_BIN, VSB as PREV_VSB

OUT = ROOT/'固件交付/KDP8-R5'
PREV = OUT.parent/'KDP8-R4'
VSB = 'KaossDJ_1.06_KDP8_R5_Master_TEST.vsb'
BIN = 'KDP8_R5_DSP.bin'


def build(asm):
    pair = link(asm,cross_return=True)
    before = (PREV/PREV_BIN).read_bytes()
    app = (PREV/PREV_VSB).read_bytes()
    assert sha256(before).hexdigest()==PREV_SPI and sha256(app).hexdigest()==PREV_APP
    new,target = pair[:2]
    sectors=tuple(i for i in range(0,len(target),4096) if before[i:i+4096]!=target[i:i+4096])
    pages={0x5000+i//1024*1024 for i,(a,b) in enumerate(zip(app[256:],new[256:])) if a!=b}
    print('R4→R5 sectors',list(map(hex,sectors)),'pages',sorted(map(hex,pages)))
    assert sectors==(0x12000,0x13000,0x1c000,0x70000) and pages=={0x5000,0xe000,0xf000}
    return pair


if __name__=='__main__':
    p=ArgumentParser()
    p.add_argument('--assembler',required=True)
    p.add_argument('--objcopy',required=True)
    p.add_argument('--export',action='store_true')
    args=p.parse_args()
    with TemporaryDirectory() as tmp:
        vsb,target=build(lambda s:assemble(s,args.assembler,args.objcopy,Path(tmp)))[:2]
    if args.export:
        from r5_install import APP_SHA,SPI_SHA
        assert sha256(vsb).hexdigest()==APP_SHA and sha256(target).hexdigest()==SPI_SHA
        OUT.mkdir(exist_ok=True)
        for name,blob in ((VSB,vsb),(BIN,target)):
            with (OUT/name).open('xb') as file:
                file.write(blob)
