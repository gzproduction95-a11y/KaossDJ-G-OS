"""Run the kernel on a pointer returned by the original DSP allocator.
Sensor enable is scripted here. No real firmware sections are assigned."""
from route import *
import check_dsp_master_runtime as rt
from side import direct_jump
from verify import table
addr=0x650000
def hook():
 src=f'''.text
 [--SP]=ASTAT; CC=P3==0; IF !CC JUMP bypass;
 [--SP]=P4;
 {load('P4',addr)}
 P4=[P4]; CC=P4==0; IF CC JUMP gate_off;
 [--SP]=(R7:0,P5:0); [--SP]=RETS;
 [--SP]=A0.W; [--SP]=A0.X; [--SP]=A1.W; [--SP]=A1.X;
 [--SP]=LC0; [--SP]=LT0; [--SP]=LB0;
 {adapter('P2',0).replace(load('P5',ctx),'P5=P4;')}
 LB0=[SP++]; LT0=[SP++]; LC0=[SP++];
 A1.X=[SP++]; A1.W=[SP++]; A0.X=[SP++]; A0.W=[SP++];
 RETS=[SP++]; (R7:0,P5:0)=[SP++];
gate_off:
 P4=[SP++];
bypass:
 ASTAT=[SP++];
 .short 0xdead,0x2533
'''+source()
 b=asm(src);j=b.index(struct.pack('<HH',0xdead,0x2533))
 return b[:j]+direct_jump(base+j,0xe7f258)+b[j+4:]
def test(requested,enabled):
 orig=r.fixture;runner=r.run_elf;oldcall=rt.call
 sent=[r.carrier(i%4,f,3) for i,f in enumerate(r.frames(-1))]
 ref=r.render(sent,raw=raw,fx=True,cues=3)
 copy=bytearray(raw)
 replace(copy,0xe9e938,call(0xe9e938,0xe7f258),call(0xe9e938,base))
 helper=0xce1000
 def alloc(a,*args):
  b=oldcall(a,*args)
  if a==0xea0fb0 and args==(3,):
   # Supply returned pointer to setup. No hardcoded heap pointer in the kernel.
   b+=rt.constant(8,addr+4)+rt.halfwords(0x9300)
   if enabled:b+=rt.call(helper)
  return b
 def fixture(image,ext,*args,**kw):
  ext[addr]=bytes(16);ext[base]=hook()
  ext[ctx]=struct.pack('<768h',*table)
  # One-time foreground setup, accelerated start at sample 255 for this short fixture.
  ext[helper]=asm(f""".text
 {load('P0',addr+4)}
 P0=[P0]; CC=P0==0; IF CC JUMP finish;
 [--SP]=(R7:4,P5:3); P5=P0;
 P1=2528 (X); R0=0;
 LSETUP(clr,clr) LC0=P1;
clr: [P0++]=R0;
 {load('P1',ctx)}
 P0=P5; P0+=32; P0+=32;
 P2=384 (X);
 LSETUP(cp1,cp2) LC0=P2;
cp1: R0=[P1++];
cp2: [P0++]=R0;
 P4=2880 (X); P4=P4+P5; P3=2944 (X); P3=P3+P5;
 """+''.join(f'P0={off} (X); P0=P0+P5; [{reg}+{k}]=P0;\n' for reg,k,off in [
 ('P5',36,1088),('P5',40,64),('P5',44,576),('P5',48,1600),('P5',52,2624),
 ('P4',0,0xbc0),('P4',16,0xfc0),('P4',20,0xb80),('P3',0,0xfc0),('P3',8,0x1be0),('P3',12,0x15d0)])+f"""
 R0=255 (X); [P4+12]=R0;
 {load('P0',addr)}
 SSYNC; [P0]=P5;
 (R7:4,P5:3)=[SP++];
finish:
 RTS;
""")
  kw['preallocate']=requested
  kw['inspect']=((addr,8),)
  return orig(image,ext,*args,**kw)
 seen=[]
 def read(sim,opts,elf,n):
  v=runner(sim,opts,elf,n+8)
  seen.extend(struct.unpack('<II',v[n:]))
  return v[:n]
 with patch.object(r,'fixture',fixture),patch.object(r,'run_elf',read),patch.object(rt,'call',alloc):
  rows=r.render(sent,raw=bytes(copy),fx=True,cues=3)
 assert rows==ref
 active,ptr=seen
 assert active==(ptr if enabled else 0)
 assert (0xe00000<=ptr<=0xe7f100-0x2780 if requested==0x2780 else ptr==0)
 print('PASS heap request',requested,'pointer',hex(ptr),'active',hex(active),'all',len(rows),'blocks unchanged')
if __name__=='__main__':
 test(0x2780,True);test(0x2780,False);test(0x80000,True)
