import sys,subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'独立模式联测'))
from envlab import ROOT,OBJCOPY,SIM
from extract_dsp_region import extract_region
from hashlib import sha256
img=(ROOT/'固件交付/DualDeck-T1/DualDeck_T1_DSP.bin').read_bytes()
assert sha256(img).hexdigest()=='37813635afb50cbf2371d936e7213ee5872216c496677d4ee986e5eeb967311e'
def disasm(start,end):
    with TemporaryDirectory() as t:
        path=Path(t)/'code'
        path.write_bytes(extract_region(img,2,start,end-start))
        return subprocess.check_output([str(Path(OBJCOPY).with_name('objdump')),'-D','-b','binary','-m','bfin',f'--adjust-vma={start}',str(path)],text=True)
if __name__=='__main__':
    for x in sys.argv[1:]:
        for line in disasm(*(int(i,16) for i in x.split('-'))).splitlines():
            if ':' in line and '\t' in line:print(line.split(':')[0],line.split('\t')[2])
