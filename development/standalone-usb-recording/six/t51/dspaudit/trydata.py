"""Only address counts. No simulated cache hit is hardware timing."""
from data51 import cached,DATA
from layout51 import active,WORK,LIMIT
from sample import one
import io,contextlib
import verify,test_rolling,joint
from t5.storage import regression as reg
from concurrent.futures import ThreadPoolExecutor
import sys
def render(n):
 with contextlib.redirect_stdout(io.StringIO()):
  g=one(n)
 startup=[(pc,a) for pc,a,size,op,v in g[1] if op=='w' and (0xff800000<=a<WORK or LIMIT<=a<0xffa00000 or 0xe80000<=a<0xea3000) and not 0xe94130<=a<0xe94150]
 assert not startup,(n,startup[:2])
 vals=g[3]
 assert not any(0xcc0000<=a<0xcc5400 for pc,a,size,op,v in vals)
 assert not any(0x51000<=pc<0x51100 and op=='w' and DATA<=a<DATA+0x4000 for pc,a,size,op,v in vals)
 raw=[(a,op) for pc,a,size,op,v in vals if DATA<=a<DATA+0x4000 and not 0x51000<=pc<0x51100]
 print('trial',n,'reads',sum(1 for a,op in raw if op=='r')/8,'writes',sum(1 for a,op in raw if op=='w')/8,'untouched_by_DMA',len({a//32 for a,op in raw}),flush=True)
if __name__=='__main__':
 with active(),cached():
  b,c=verify.target()
  print(c.hashes,'heap 3 record',verify.extract_region(c.dsp,2,0xe8242c,4).hex())
  verify.check_copy()
  reg.verify_fixture(c,b.blocks,b.patches)
  print('layout OK')
  verify.fixture(True,48000);verify.fixture(False,48000)
  ids=list(map(int,sys.argv[1:])) or list(range(1,87))
  with ThreadPoolExecutor(2) as pool:
   results=list(pool.map(verify.compare,ids))
  print('stock matches',sum(x[1]=='MATCH' for x in results),[x for x in results if x[1]!='MATCH'][:5])
  assert all(x[1]=='MATCH' for x in results)
  for n in ids:render(n)
  for n in test_rolling.PROGRAMS:
   a,b=test_rolling.trial(n,False),test_rolling.trial(n,True)
   assert a[3:]==b[3:] and a[3]>1000
   print('loop',n,a[3:])
  for a,b in [(52,75),(75,52)]:joint.joint(a,b,3,512)
