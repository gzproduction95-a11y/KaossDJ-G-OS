"""Blackfin fixture only. No installer, no flash writes, no device I/O."""
from pathlib import Path
from unittest.mock import patch
import os,sys,struct,subprocess
ROOT=Path(__file__).resolve().parents[2]
BT=ROOT/'离线研究/BTT短时复核/BF527'
os.chdir(BT)
import route as bt
import pool
import verify
import render as r
import check_dual_realtime as d
import check_dsp_master_runtime as rt
from envlab import SIM,ASM,OBJCOPY
from side import asm,call,direct_jump
from struct import pack,unpack,pack_into,unpack_from
from hashlib import sha256
from functools import lru_cache
fx=d.fx
fx.SUPPORTED_STOCK+=(37,)
engine=fx.Engine(Path(SIM),Path(ASM),Path(OBJCOPY))
raw=bt.raw
# Move BTT test plumbing outside the FX scratch windows. No target addresses assigned.
pool.addr=0x84000; TRACE=0x4100000
def section(a,n):return r.extract_region(raw,2,a,n)
def baseline():
 print('T3.3',sha256(raw).hexdigest())
 for a,n in [(0xe9e618,8),(0xadea46,4),(0xade9c0,12),(0xade9d8,8),(0xffa03334,180),(0xffa03444,18),(0xffa03536,224),(0xffa03276,0x400),(0xe9e938,8),(0xe9eb4e,50)]:
  print(hex(a),n,section(a,n)==engine.region(a,n))
 print('sections',[(hex(k),len(v)) for k,v in r.source(raw)[0].items()])
 print('TRACE',hex(d.TRACE), r.frames(-1)[0])
if __name__=='__main__' and len(sys.argv)==1:baseline()

@lru_cache(None)
def snapshot(start,index=24):
 # Carry the preceding raw PCM through the native streaming kernel to exercise
 # the costly scoring phase without rendering three seconds of unrelated FX.
 state=bt.init(bt.ctx)
 if not start:return state
 code=asm(f""".text
 SP.L=0; SP.H=8; {d.load('P5',bt.ctx)}
 P0.L=0; P0.H=5; {d.load('R7',start)}
each:
 R0=W[P0++] (X); [--SP]=P0; [--SP]=R7;
 CALL stream;
 R7=[SP++]; P0=[SP++]; R7+=-1; CC=R7==0; IF !CC JUMP each;
 {d.load('P0',bt.ctx)}
 R1=10112 (X); P1=R1;
 LSETUP(rd,wr) LC0=P1;
rd: R0=B[P0++] (Z);
wr: OUTC R0;
 R0=0; .short {verify.HALT}
"""+bt.source())
 with verify.pcm.open('rb') as f:
  f.seek(index*96000)
  return verify.run(code,[(bt.ctx,state),(0x50000,f.read(96000))],len(state))

def run(pair=(52,52),blocks=228,btt=None,cues=3,master=127,lift=False,mode=6,check=False,mute=-1):
 stages=((pair[0],(106,116),127),(pair[1],(95,32),127))
 # The release helper compares R7 to a count down. T3.3 pump counts up.
 times=(blocks//2,blocks*3//4) if lift else (None,None)
 at=tuple((blocks-t)*4 if t is not None else None for t in times)
 setup,events=d.prepare_stages(engine,stages,at,blocks)
 C=d.dsp
 pieces={d.COPY:asm(d.copy_asm()),d.SAVE_A:asm(d.copy_asm(d.A_WINDOWS)),
         d.POINTERS:b''.join(pack('<H',x) for x in d.pointer_offsets(pair[0])),
         d.RELOCATE:asm(d.relocate_asm(len(d.pointer_offsets(pair[0])))),
         d.METER:pack('<II',0,TRACE),d.HOOK:asm(d.callback_hook()),0x51000:engine.dma}
 kernel=asm((fx.LAB/'dual_active_slots.S').read_text())
 if btt is not None:
  pieces.update({pool.addr:pack('<I',bt.ctx),bt.base:pool.hook(),bt.ctx:snapshot(btt)})
 # Duplicated FX and T3 fixtures share temporary test addresses; move
 # the T3 fixture batch, command table, object and all input buffers.
 originit=rt.initialize
 origfixture=r.fixture
 origcall=rt.call
 def initialize(image,*args):
  low,code,regions=originit(image,*args)
  regions[0xffa00000]=bytearray(image[0xffa00000])
  return low,code,regions
 def setup_call(addr,*args):
  b=origcall(addr,*args)
  if addr==rt.BATCH:return origcall(0xFFA09DB0,12000)+setup+b
  return b
 def modify(image,ext,overlay,assembler,*args,**kw):
  def emit(s):
   if 'ready: ' in s:
    target=r.load('P1',0xe9eb4e)+' CALL(P1);'
    assert s.count(target)==1
    s=s.replace(target,f"""R2=SYSCFG; BITSET(R2,1); SYSCFG=R2;
 R2=CYCLES; [--SP]=R2;
 {events}
 {r.load('R0',C.OBJECT)} {target}
 R1=CYCLES; R2=[SP++]; R1=R1-R2;
 .rept 4
 OUTC R1; R1>>=8;
 .endr
 {r.load('P0',d.METER+4)}
 P0=[P0]; P0+=-64;
 .rept 64
 R0=B[P0++] (Z); OUTC R0;
 .endr
 """)
   return assembler(s)
  return origfixture(image,ext,overlay,emit,*args,**kw)
 runner=r.run_elf
 runtime_elf=rt.make_elf
 def prepare(items):
  by_addr={a:bytearray(b) for _,a,b in items}
  assert len(by_addr)==len(items)
  def guard(loc,length):
   assert section(loc,length)==engine.region(loc,length),hex(loc)
  for loc,length in [(0xadea46,4),(0xade9c0,12),(0xade9d8,8),(0xe9e618,8),(0xffa03276,0x400)]:guard(loc,length)
  put=d.prepare_graph(by_addr,48000)
  put(C.OBJECT+16,pack('<3I',d.DATA+0x720,d.WORK+0xe8,d.DATA+0x908))
  put(0xe9e618,C.constant(9,d.HOOK))
  put(0xADEA46,C.halfwords(0x3002,0))
  put(0xADE9C0,C.constant(9,d.WORK+0xd90+12)+C.halfwords(0x910e,0))
  put(0xADE9D8,C.constant(2,2*d.SLOT_SIZE))
  for lo,hi in ((0x3334,0x33e8),(0x3444,0x3456),(0x3536,0x3616)):
   put(0xffa00000+lo,kernel[lo-0x3334:hi-0x3334])
  if btt is not None:
   assert section(0xe9e938,4)==call(0xe9e938,0xe7f258)
   put(0xe9e938,call(0xe9e938,bt.base))
  assert not set(by_addr)&set(pieces)
  by_addr.update(pieces)
  starts=sorted(by_addr)
  for a,b in zip(starts,starts[1:]):assert a+len(by_addr[a])<=b,(hex(a),hex(b))
  return runtime_elf([(f'.i{a:x}',a,buf) for a,buf in by_addr.items()])
 measured=[];src=bytearray();first=bytearray();end=[]
 def read(sim,opts,elf,size):
  with d.TemporaryDirectory() as tmp:
   p=Path(tmp)/'joint.elf';p.write_bytes(elf)
   result=subprocess.run([sim,*opts[:-1],f'--watch-cycles-break={120000000+blocks*60000}',p],capture_output=True,timeout=300)
  data=result.stdout
  assert not result.returncode and len(data)==size+blocks*68+8,(result.returncode,len(data),size+blocks*68+8,result.stderr[-250:])
  out=bytearray()
  for i in range(blocks):
   row=data[260*i:260*i+260];measured.append(unpack_from('<I',row)[0])
   for k in range(4):
    pos=4+k*16;src.extend(row[pos:pos+8]);first.extend(row[pos+8:pos+16])
   out.extend(row[68:])
  end.extend(unpack('<II',data[-8:]))
  assert end[0]==TRACE+blocks*64,hex(end[0])
  out.extend(data[260*blocks:-8])
  return bytes(out)
 def inject(*args,**kw):
  kw['inspect']=((d.METER+4,4),(bt.ctx+2880+28 if btt is not None else d.METER,4))
  return modify(*args,**kw)
 fs=r.frames(mute)
 sent=[r.carrier(i%4,fs[i%len(fs)],3) for i in range(4*(blocks-68))]
 if mode==4:
  sent=[tuple(((x&65535)<<16)|(((i%4)^(3 if j==1 else 0))<<8) for j,x in enumerate(fs[i%len(fs)][:4])) for i in range(4*(blocks-68))]
 with patch.multiple(rt,initialize=initialize,call=setup_call,make_elf=prepare,
       BATCH=0x80000,INPUT=0x1000000,UART_INPUT=0x82000,UART_OBJECT=0x83000,PREPARE_HISTORY=0x81000),patch.multiple(r,fixture=inject,run_elf=read):
  rows=r.render(sent,raw=raw,fx=True,master=master,cues=cues)
 peak=max(measured)
 second=b''.join(pack('<8i',*row[:8]) for row in rows)
 print(pair, 'mute',mute, 'cues',cues,'out',mode,'BTT start',btt,'lift',lift,'Master',master,'peak',peak,'at',measured.index(peak),'active peak',max(measured[67:-10]),'over',sum(x>=43008 for x in measured),'bpm100',end[1],'pcm',sha256(second).hexdigest()[:12],flush=True)
 assert all(any(b) for b in (src,first,second))
 buses=r.buses(rows)
 assert len(measured)==blocks and min(measured)>0
 assert any(buses[0]) and bool(any(buses[1]))==bool(master)
 if check:
  for (program,xy,depth),t,source,actual in zip(stages,times,(src,first),(first,second)):
   oracle=engine.run(engine.preset(program),bytes(source),xy=xy,depth=depth,rate=48000,standalone_init=True,release_at=None if t is None else t*4)
   assert oracle.pcm==actual,(program,next(k for k,(a,b) in enumerate(zip(oracle.pcm,actual)) if a!=b)//8)
  print('both FX stages match factory references',flush=True)
 return rows,measured,end[1]
if __name__=='__main__' and len(sys.argv)>1:
 run(blocks=int(sys.argv[1]),check=True)
