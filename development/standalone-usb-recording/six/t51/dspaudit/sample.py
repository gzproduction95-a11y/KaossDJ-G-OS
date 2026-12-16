"""T5 single-wheel CPU access audit. Keep GNU sim's synchronous MDMA fixture."""
from joint import *
from collections import Counter
from pathlib import Path
import tempfile,subprocess
from t5.panel.dsp.check_controller import stop
HERE=Path(__file__).resolve().parent
def mark(s):return fx.absolute_write(0x5ff00,s)
def one(n=52,primary=1,frames=8):
 b,c=target()
 g={a:bytearray(data) for a,data in fixture(True,48000).items()}
 def put(a,z):
  for k,x in g.items():
   if k<=a and a+len(z)<=k+len(x):x[a-k:a-k+len(z)]=z;return
  raise ValueError(hex(a))
 model(put)
 for addr in (0xffa0ae46,0xffa07eac,0xffa0806a,0xffa07d70,0xffa0aee4):put(addr,C.halfwords(0x6000,0x0010))
 put(0xff803db0,b'\x01\0\0\0')
 def tick(mode=None):
  code=b'' if mode is None else fx.absolute_write(isr.MODE,mode)
  return code+fx.absolute_write(isr.DATA+0x908,0x4050607)+fx.absolute_write(isr.DATA+0x90c,0x5060708)+C.constant(0,isr.DATA+0x720)+C.constant(1,isr.WORK+0xe8)+C.call(isr.BASE)+C.readout(((isr.MODE,4),(isr.DATA+0x918,8)))
 code=init()+d.preset(engine,primary,(64,64),127)+xy(64,64,False,lambda a:a)
 # verify fixture T4 wrapper leaves native unarmed
 code+=mark(2)+tick()*frames+mark(1)+start(1,n,64,64)+pump()+mark(3)+tick()*frames+mark(4)+tick(10)*frames+mark(5)+stop(1)+mark(6)+tick()*frames+mark(0)+C.halfwords(0x6000,C.HALT)
 elf=C.make_elf([('.entry',C.ENTRY,code),('.mdma',0x51000,engine.dma)]+[(f'.a{a:x}',a,z) for a,z in g.items()])
 opts=C.SIM_OPTIONS[:-1]+('--watch-cycles-break=100000000','--memory-region=0xffc00000,0x10000')
 with tempfile.TemporaryDirectory(dir=HERE) as tmp:
  path=Path(tmp)/'trace.elf';path.write_bytes(elf)
  out=subprocess.run([HERE/'trace-run',*opts,str(path)],capture_output=True,timeout=60)
 assert out.returncode==0, (out.returncode,out.stderr[-300:])
 print('test',n,[tuple(hex(q) for q in row) for row in list(iter_unpack('<III',out.stdout))[::frames]])
 groups={}
 for line in out.stderr.decode().splitlines():
  if line.startswith('marker '):idx=int(line.split()[1]); groups[idx]=[];continue
  pc,a,size,op,v=line.split()
  groups[idx].append((int(pc,16),int(a,16),int(size),op,int(v,16)))
 for idx in [2,3,4,6]:
  ext=[(pc,a,size,op,v) for pc,a,size,op,v in groups[idx] if 0x31000<=a<0xe00000 and not (0x51000<=pc<0x51100)]
  cb=[x for x in ext if 0xcc0000<=x[1]<0xcc8800]
  print(idx,'ext',len(ext)/frames,'shadow',len(cb)/frames,'reads',len([x for x in cb if x[3]=='r'])/frames,'writes',len([x for x in cb if x[3]=='w'])/frames,'B/frame',sum(x[2] for x in cb)/frames,'MB/s',round(sum(x[2] for x in cb)*.048/frames,1),'hot',Counter(hex(x[1]//1024*1024) for x in cb).most_common(4))
 for idx in [1,5]:
  other=[(pc,a,size,op,v) for pc,a,size,op,v in groups[idx] if op=="w" and not (0xff906c00<=a<0xff908000) and (0xff800000<=a<0xffa00000 or 0xe80000<=a<0xea3000)]
  print(idx,'native writes',len(other),'sample',[(hex(pc),hex(a),hex(v)) for pc,a,size,op,v in other[6:]])
 return groups
if __name__=='__main__':
 for n in list(map(int,sys.argv[1:])) or [52]:one(n)
