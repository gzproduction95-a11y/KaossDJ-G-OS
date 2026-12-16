from headers import *
from extract_dsp_region import extract_region as read
import os,sys,subprocess,tempfile
def listing(a,n):
 b=read(buf,2,a,n)
 with tempfile.NamedTemporaryFile(dir=Path(__file__).parent) as f:
  f.write(b);f.flush()
  z=subprocess.check_output([os.environ['KDJ_OBJDUMP'],'-b','binary','-m','bfin','-D','-z',f'--adjust-vma={a}',f.name]).decode().splitlines()
  return '\n'.join(i.split(':')[0]+' '+i.split('\t')[-1] for i in z if '\t' in i and i.split('\t')[-1].strip())
if __name__=='__main__':
 for spec in sys.argv[1:]:
  a,n=[int(x,16) for x in spec.split('+')];print(listing(a,n))
