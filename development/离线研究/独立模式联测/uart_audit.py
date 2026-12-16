"""Pin the UART findings to bytes in the original image and R10.3."""
from envlab import ROOT,OBJCOPY
from extract_dsp_region import extract_region
from hashlib import sha256
from tempfile import TemporaryDirectory
from pathlib import Path
import subprocess,json,re
def audit():
    evidence=json.loads((ROOT/'standalone-usb-recording/音频侧串口和引脚-REA证据.json').read_text())
    assert evidence['artifacts'][0]['digest']['sha256']==sha256((ROOT/'KAOSS-DJ-1.06-只读分析.elf').read_bytes()).hexdigest()
    r=next(x for x in evidence['records'] if x['parameters'].get('procedure')=='0xc878')
    assert '0x7a12,0x60' in r['normalized_result'].replace(' ','')
    print('REA prior record',r['evidence_id'],'baud constant',int('7a12',16),'check entry separately')
    original=(ROOT/'incoming/KAOSS-DJ_SPI_000000-0EFFFF_c22015.bin').read_bytes()
    assert sha256(original).hexdigest()=='efc8c62bd4dec34561f5abf87ceaa9c6a5e722b646eb52692f507184c2ae0a45'
    current=(ROOT/'固件交付/KDP8-R10.3/KDP8_R10.3_DSP.bin').read_bytes()
    objdump=str(Path(OBJCOPY).with_name('objdump'))
    with TemporaryDirectory() as t:
        path=Path(t)/'window'
        for start,end,check in [
            (0xb045bc,0xb0477e,{0xb045fc:'R0 = 0x2',0xb04606:'W[P1] = R0.L',0xb0460a:'R0 = 0x1',
              0xb04614:'W[P2] = R0.L',0xb046c2:'R0 = 0x2',0xb046cc:'W[P1] = R0.L',0xb046d0:'R0 = 0x1',
              0xb046da:'W[P2] = R0.L',0xb04726:'R2 = 0x80',0xb04776:'CALL 0x0xb045bc',0xb0477a:'CALL 0x0xb0467e'}),
            (0xffa05ffc,0xffa06082,{0xffa05ffc:'P1 = 0x400',0xffa06028:'R0.L = 0xf860',
              0xffa06034:'B[P1] = R3',0xffa06044:'P1 = 0x2000',0xffa06070:'R0.L = 0xb860'}),
            (0xb04b3a,0xb04b74,{0xb04b44:'P2 = 0xec4',0xb04b4c:'[P2] = R0',0xb04b5a:'W[P1] = R0.L',0xb04b68:'BITSET (R0, 0x0)'}),
            (0xb04bb8,0xb04bf4,{0xb04bb8:'R1.L = 0xb860',0xb04bc2:'P2 = 0xe44',0xb04bca:'[P2] = R0',
              0xb04bd8:'W[P1] = R0.L',0xb04be6:'BITSET (R0, 0x0)'}),
            (0xb0481a,0xb048b8,{0xb04842:'CALL 0x0xb02e06',0xb04884:'R6.L = 0xf860',0xb048ac:'CALL 0x0xb02e06'})]:
            blob=extract_region(original,2,start,end-start)
            assert blob==extract_region(current,2,start,end-start)
            path.write_bytes(blob)
            lines=subprocess.check_output([objdump,'-D','-b','binary','-m','bfin',f'--adjust-vma={start}',str(path)],text=True)
            for a,statement in check.items():
                line=next(x for x in lines.splitlines() if x.strip().startswith(hex(a)[2:]+':'))
                assert statement in line,(statement,line)
            print('PASS stock = R10.3',hex(start),hex(end),sha256(blob).hexdigest())
if __name__=='__main__':audit()
