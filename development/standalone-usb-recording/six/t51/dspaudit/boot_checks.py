"""Diff matched execution of T5 boot code with and without a smaller L1 heap."""
from boot import *
from collections import Counter
def events(log):
 return [(int(p,16),int(a,16),int(sz),op,int(v,16)) for p,a,sz,op,v in [line.split() for line in log.decode().splitlines() if len(line.split())==5]]
def prove(file=buf):
 src=read(file,2,0xe82404,48)
 assert struct.unpack_from('<I',src,12)[0]==STACK
 assert struct.unpack_from('<I',src,16)[0] in (TOP-STACK-1,NEW-STACK-1)
 assert read(file,2,0xff802e24,96)==read(buf,2,0xff802e24,96)
 assert read(file,2,0xffa00054,0x30)==read(buf,2,0xffa00054,0x30)
 _,tr=boot(NEW,file=file,extra=C.call(0xffa05b2c,0x3b))
 ctl=[(a,v) for pc,a,sz,op,v in events(tr) if a in (0xffe00004,0xffe01004) and op=='w']
 assert ctl==[(0xffe01004,0x6),(0xffe00004,0x100b)],ctl
 print('Factory memory configuration',[(hex(a),hex(v)) for a,v in ctl])
 p,tr0=boot(TOP,file=buf); q,tr1=boot(NEW,file=file)
 g,h=events(tr0),events(tr1)
 assert len(g)==len(h)
 changed=[(x,y) for x,y in zip(g,h) if x!=y]
 for x,y in changed:assert x[:4]==y[:4] and x[1] in (SIZE_AT,STACK+4) and x[-1]-y[-1]==TOP-NEW,(x,y)
 assert p[:40]==q[:40] and p[44:36+NEW-STACK]==q[44:36+NEW-STACK]
 end=struct.unpack_from('<I',q,36+12)[0]
 head=max(a+sz for pc,a,sz,op,v in h if op=='w' and STACK<=a<TOP)
 depth=STACK-min(a for pc,a,sz,op,v in h if op=='w' and 0xff903000<=a<STACK)
 print('VDK boot calls only, no scheduler. Accesses',len(g),'changed heap size events',len(changed),'top',hex(end),'max write end',hex(head),'spare',NEW-end,'bootstrap stack incl 128B fixture headroom',depth)
 print('top end RAM lines touched:',sorted({hex(a>>8) for pc,a,sz,op,v in h if op=='w' and STACK<=a<TOP})[-3:])
 for requests in [(0x1400,2048,512,128,64,32,8,8,8,8,8,8,8,8,8), (3072,256,128,64,8,8,8,8,8), (4096,)+(208,)*19]:
  extra=b''
  for i,n in enumerate(requests):extra+=C.constant(1,n)+C.call(0xea0fb0,1)+C.constant(8,0x100000+4*i)+C.halfwords(0x9300)
  _,tr=boot(NEW,file=file,extra=extra)
  result=[v for pc,a,sz,op,v in events(tr) if op=='w' and 0x100000<=a<0x100000+4*len(requests)]
  assert len(result)==len(requests) and 0 in result and any(result)
  assert all(a==0 or STACK<=a<a+n<=NEW for a,n in zip(result,requests))
  print('guard PASS',len(requests),'allocations',sum(1 for x in result if x),'returned zero',result.count(0),'max end',hex(max(a+n for a,n in zip(result,requests))))
if __name__=='__main__':
 if '--integrated' in sys.argv:
  from candidate51 import isolated,candidate
  with isolated():
   _,c=candidate();print('Integrated pair',c.hashes[:2])
   prove(c.dsp)
 else:prove()
