from inspect_live import raw,extract_region,objdump
from collections import Counter
from tempfile import NamedTemporaryFile
from struct import unpack_from
import re,subprocess
def listing(a,n):
 data=extract_region(raw,2,a,n)
 with NamedTemporaryFile() as f:
  f.write(data);f.flush()
  return subprocess.check_output([objdump,'-b','binary','-m','bfin','-D','-z',f'--adjust-vma={a}',f.name]).decode()
regions=[(0xad3a60,0xb27150-0xad3a60),(0xe80000,0x21754),(0xffa00000,0xc000),(0x2000,0x1000)]
def possible():
 for a,n in regions:
  buf=extract_region(raw,2,a,n)
  for i in range(0,n-7,2):
   op,lo,op2,hi=unpack_from('<4H',buf,i)
   if 0xe100<=op<=0xe11f and op2==op+64:yield a+i,(hi<<16)|lo
if __name__=='__main__':
 from pathlib import Path
 with open('addresses.txt','w') as out:
  for p,t in possible():
   if 0x100000<=t<0x1000000:print('%08x %08x'%(p,t),file=out)
