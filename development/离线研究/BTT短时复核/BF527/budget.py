"""Compare simulated mixer call deltas. Reserve RAM using the original allocator.
The test instrument, code and data remain in simulator-only sections."""
from route import *
import check_dsp_master_runtime as rt
from check_dsp_background_layout import HEAP_LENGTH
from side import extract_region
def measure():
 addr=0x650000
 data=addr+4
 n=116
 original=r.fixture;runner=r.run_elf;old_call=rt.call
 timing=[]
 def allocator(a,*args):
  p=old_call(a,*args)
  if a==0xea0fb0 and args==(3,):p+=rt.constant(8,addr)+rt.halfwords(0x9300)
  return p
 def timed(image,ext,overlay,assembler,*args,**kw):
  def emit(s):
   if 'ready: ' in s:
    target=load('P1',0xe9eb4e)+' CALL(P1);'
    assert target in s
    s=s.replace(target,f'''R2=2; SYSCFG=R2; R2=CYCLES; [--SP]=R2;
{target}
R1=CYCLES; R2=[SP++]; R1=R1-R2;
{load('P1',data)}
R0=R7<<2; P2=R0; P1=P1+P2; [P1]=R1;''')
   return assembler(s)
  if base in ext:kw['preallocate']=0x2780
  kw['inspect']=kw.get('inspect',())+((addr,4+n*4),)
  ext[addr]=bytes(4+n*4)
  return original(image,ext,overlay,emit,*args,**kw)
 def read(sim,opts,elf,size):
  v=runner(sim,opts,elf,size+4+n*4)
  timing.append(struct.unpack('<117I',v[size:]))
  return v[:size]
 fs=r.frames(-1)
 sent=[r.carrier(i%4,f,3) for i,f in enumerate(fs)]
 limit=0xe00001+struct.unpack('<I',extract_region(raw,2,HEAP_LENGTH,4))[0]
 for fx in [False,True]:
  state=init(ctx)
  struct.pack_into('<I',state,2880+12,255)
  struct.pack_into('<I',state,2880+24,1)
  struct.pack_into('<I',state,0xb80+4,770)
  with patch.object(r,'fixture',timed),patch.object(r,'run_elf',read),patch.object(rt,'call',allocator):
   observe(sent,adapter('P2',0),state,fx)
  new,old=timing[-2:]
  ptr=new[0]; assert 0xe00000<=ptr<ptr+0x2780<=limit,hex(ptr)
  assert min(old[1:]) and min(new[1:])
  print('FX',fx,'heap',hex(ptr),'limit',hex(limit),'peak base',max(old[1:]),'peak with kernel',max(new[1:]),'peak delta',max(x-y for x,y in zip(new[1:],old[1:])), 'active peak',max(new[61:109]))
if __name__=='__main__':measure()
