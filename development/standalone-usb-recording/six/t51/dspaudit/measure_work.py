"""Measure address traffic and touched stack bytes, not elapsed hardware cycles."""
from layout51 import active, WORK, OLD_WORK, LIMIT
from sample import one, C, target
import io,contextlib,sys
from statistics import mean
def measure(n,frames=8):
 with contextlib.redirect_stdout(io.StringIO()):
  g=one(n,1,frames)
 stats=[]
 for idx in [2,3,4,6]:
  cb=[x for x in g[idx] if 0xcc0000<=x[1]<0xcc8800 and not 0x51000<=x[0]<0x51100]
  fast=[x for x in g[idx] if WORK<=x[1]<LIMIT and not 0x51000<=x[0]<0x51100]
  assert not any(OLD_WORK<=x[1]<OLD_WORK+0x1400 for x in g[idx]),(n,idx)
  assert not any(0xff904600<=x[1]<WORK or LIMIT<=x[1]<0xffa00000 for x in g[idx]),(n,idx)
  assert not any(0x51000<=x[0]<0x51100 and x[3]=='w' and 0xcc0000<=x[1]<0xcc4000 for x in g[idx])
  stats.append((len(cb)/frames,len(fast)/frames,round(sum(x[2] for x in cb)*.048/frames,1)))
 for idx in [1,5]:
  other=[(pc,a,size,op,v) for pc,a,size,op,v in g[idx] if op=='w' and (0xff800000<=a<WORK or LIMIT<=a<0xffa00000 or 0xe80000<=a<0xea3000) and not 0xe94130<=a<0xe94150]
  assert not other,(n,idx,other[:3])
 def stack(idx):
  return C.STACK-128-min(x[1] for x in g[idx] if C.STACK-0x2000<=x[1]<C.STACK)
 levels=[stack(j) for j in [1,3,4,5]]
 print(n,*stats[1],*levels,flush=True)
 return (n,*stats[1],*levels)
if __name__=='__main__':
 with active():
  print('trial',target()[1].hashes[:2])
  print('FX ext_access_per_frame L1_access_per_frame ext_MB_per_sec touched_stack_load audio shadow stop')
  rows=[measure(n) for n in (list(map(int,sys.argv[1:])) or range(1,87))]
  print('maxima',*[max(row[j] for row in rows) for j in range(1,len(rows[0]))])
  print('averages',*[round(mean(row[j] for row in rows),2) for j in (1,2,3)])
