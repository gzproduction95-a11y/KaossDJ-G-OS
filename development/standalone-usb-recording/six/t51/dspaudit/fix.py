"""In-memory relocation trial; does not write a DSP image."""
from sample import *
import shadow
import io,contextlib
original=shadow.new
def own(a):
 if 0xe9b28c<=a<0xe9b294:return 0xcc8700+(a-0xe9b28c)
 return original(a)
def run_inspect(n):
 with contextlib.redirect_stdout(io.StringIO()):
  g=one(n,1,4)
 dma=[(pc,a,sz,op,v) for pc,a,sz,op,v in g[3] if 0x51000<=pc<0x51100 and 0xcc0000<=a<0xcc8800]
 foreign=[(pc,a,sz,op,v) for pc,a,sz,op,v in g[1] if op=='w' and (0xff800000<=a<0xffa00000 or 0xe80000<=a<0xea3000) and not 0xe94130<=a<0xe94150]
 actual=[(pc,a,sz,op,v) for pc,a,sz,op,v in g[3] if 0xcc0000<=a<0xcc8800 and not 0x51000<=pc<0x51100]
 print(n,'foreign',len(foreign),[(hex(pc),hex(a)) for pc,a,_,_,_ in foreign[:8]],'dma',Counter((hex(a//256*256),op) for pc,a,sz,op,v in dma),'hot',Counter(hex(a//256*256) for pc,a,sz,op,v in actual).most_common(8),flush=True)
if __name__=='__main__':
 shadow.new=own
 print('trial',target()[1].hashes[:2])
 for n in list(map(int,sys.argv[1:])) or range(1,87):run_inspect(n)
