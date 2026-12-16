from pathlib import Path
import sys,os,subprocess,tempfile
root=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(root/'standalone-usb-recording'))
from extract_dsp_region import extract_region
objdump=os.environ.get('KDJ_DUMP','/private/tmp/kaoss-bfin.WC3WNCzc/obj/binutils/objdump')
raw=next((root/'固件交付/DualDeck-T3.3').glob('*.bin')).read_bytes()
def dis(a,n):
 data=extract_region(raw,2,a,n)
 with tempfile.NamedTemporaryFile() as fp:
  fp.write(data);fp.flush()
  subprocess.run([objdump,'-b','binary','-m','bfin','-D','-z',f'--adjust-vma={a}',fp.name],check=True)
if __name__=='__main__':dis(int(sys.argv[1],16),int(sys.argv[2],16))
