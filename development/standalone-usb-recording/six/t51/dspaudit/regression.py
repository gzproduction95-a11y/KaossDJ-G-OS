"""Sanity checks for the relocatable L1-B WORK candidate."""
from layout51 import active, WORK, OLD_WORK, LIMIT, HEAP_LENGTH, SHORTER
from sample import one
from verify import compare, target, fixture, check_copy, extract_region
import test_rolling, joint
from concurrent.futures import ThreadPoolExecutor
from struct import unpack_from
import sys

def regress():
 with active():
  import shadow
  b,c=target()
  print('memory-only',c.hashes[:2])
  assert extract_region(c.dsp,2,HEAP_LENGTH,4)==SHORTER
  check_copy()
  print('dispatch length',len(b.blocks[0xcc9800]),'payload pretable bytes',len(b.blocks[0xccb000][:0x7f0].rstrip(bytes(1))))
  for a,v in [*shadow.code().items(),*b.blocks.items()]:
   if isinstance(v,int) or a==0xcf5000:continue
   for i in range(0,len(v)-7,2):
    op,lo,hiop,hi=unpack_from('<4H',v,i)
    if 0xe100<=op<=0xe11f and hiop==op+64:
     val=lo+(hi<<16)
     assert not OLD_WORK<=val<OLD_WORK+0x1400,(hex(a+i),hex(val))
  fixture(True,48000);fixture(False,48000)
  with ThreadPoolExecutor(2) as pool:
   results=list(pool.map(compare,range(1,87)))
  print('stock 512-frame matches',sum(row[1]=='MATCH' for row in results),[r for r in results if r[1]!='MATCH'][:4])
  assert all(r[1]=='MATCH' for r in results)
  for n in test_rolling.PROGRAMS:
   a,b=test_rolling.trial(n,False),test_rolling.trial(n,True)
   assert a[3:]==b[3:] and a[3]>1000
   print('loop',n,a[3:])
  for a,b in [(52,75),(75,52),(33,79),(79,33)]:joint.joint(a,b,3,512)
  print('PASS')
if __name__=='__main__':regress()
