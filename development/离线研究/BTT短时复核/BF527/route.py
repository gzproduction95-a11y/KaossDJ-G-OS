"""In-memory fixture overlay. No image construction or device access."""
from pathlib import Path
from hashlib import sha256
import struct
from unittest.mock import patch
import render as r
from side import call,replace,asm
from stream import init,source
from check_dsp_master_runtime import load
from check_dsp_mix import ENTRY
ROOT=Path(__file__).resolve().parents[3]
binfile=next((ROOT/'固件交付/DualDeck-T3.3').glob('*.bin'))
raw=binfile.read_bytes()
assert sha256(raw).hexdigest()=='8cd0cfe9de07b1262823da3c4e2480e7570882d6669bff8b020564626548a00b'
base=0xce0000
ctx=0xce2000
log=0xce8000
def observe(sent,body='',state=None,fx=True,master=127,cues=3):
 n=68+len(sent)//4
 rawcopy=bytearray(raw)
 replace(rawcopy,0xe9e938,call(0xe9e938,0xe7f258),call(0xe9e938,base))
 data=asm(f'''.text
 [--SP]=ASTAT; CC=P3==0; IF !CC JUMP bypass;
 [--SP]=(R7:0,P5:0); [--SP]=RETS;
 [--SP]=A0.W; [--SP]=A0.X; [--SP]=A1.W; [--SP]=A1.X;
 [--SP]=LC0; [--SP]=LT0; [--SP]=LB0;
 {load('P4',log)}
 P0=[P4];
 R0=[P1]; [P0++]=R0; R0=[P1+4]; [P0++]=R0;
 R0=[P2]; [P0++]=R0; R0=[P2+4]; [P0++]=R0;
 [P4]=P0;
 {body}
 LB0=[SP++]; LT0=[SP++]; LC0=[SP++];
 A1.X=[SP++]; A1.W=[SP++]; A0.X=[SP++]; A0.W=[SP++];
 RETS=[SP++]; (R7:0,P5:0)=[SP++];
bypass:
 ASTAT=[SP++];
 .short 0xdead,0x2533
'''+source())
 from side import direct_jump
 j=struct.pack('<HH',0xdead,0x2533)
 off=data.index(j)
 data=data[:off]+direct_jump(base+off,0xe7f258)+data[off+4:]
 orig=r.fixture;runner=r.run_elf;extra=[]
 def fixture(image,ext,*args,**kw):
  ext[base]=data;ext[ctx]=state if state else init(ctx);ext[log]=struct.pack('<I',log+4)+bytes(n*16+128)
  kw['inspect']=((log,4+n*16),(ctx+2880,32),(ctx+0xbc0,512))
  return orig(image,ext,*args,**kw)
 def reader(sim,opts,elf,size):
  v=runner(sim,opts,elf,size+n*16+548)
  t=v[size:];assert len(t)==548+n*16
  assert int.from_bytes(t[:4],'little')==log+4+n*16, t[:4]
  extra.extend([list(struct.iter_unpack('<4i',t[4:-544])),struct.unpack('<8I',t[-544:-512]),struct.unpack('<256h',t[-512:])])
  return v[:size]
 with patch.object(r,'fixture',fixture),patch.object(r,'run_elf',reader):
  rows=r.render(sent,raw=bytes(rawcopy),fx=fx,master=master,cues=cues)
 assert r.render(sent,raw=raw,fx=fx,master=master,cues=cues)==rows
 return extra
def adapter(ptr,offset):
 # 4 to 1 boxcar in each channel, stronger average wins, no L/R phase cancellation.
 return f"""
 P0={ptr}; P0+={offset}; R2=0; R3=0;
 .rept 4
 R0=[P0]; R1=[P0+8]; R0>>>=16; R1>>>=16;
 R2=R2+R0; R3=R3+R1; P0+=16;
 .endr
 R0=ABS R2; R1=ABS R3; CC=R0<R1; IF CC R2=R3;
 R0=R2>>>2;
 {load('P5',ctx)}
 CALL stream;
 """
def choose(a,b):
 x=sum(a);y=sum(b)
 return (x if abs(x)>=abs(y) else y)//4
def exercise():
 for source_id,(ptr,off) in enumerate([('P1',4),('P2',4),('P2',0),('P1',0)]):
  for mode in (4,6):
   for fx in (False,True):
    mask=3 if source_id>=2 else 0
    fs=r.frames(-1)
    if mode==6:sent=[r.carrier(i%4,f,mask) for i,f in enumerate(fs)]
    else:
     sent=[tuple(((x&65535)<<16)|(((i%4)^(3 if j==1 else 0))<<8) for j,x in enumerate(f[:4])) for i,f in enumerate(fs)]
    state=init(ctx)
    # Start once with active FFT and once with active correlation work.
    struct.pack_into('<I',state,2880+12,255)
    if fx:
     struct.pack_into('<I',state,2880+24,1)
     struct.pack_into('<I',state,0xb80+4,570)
    obs,st,ring=observe(sent,adapter(ptr,off),state,fx,127 if fx else 0)
    assert st[1]==1 and st[3]==255+len(obs)
    for b in range(60,108):
     if source_id<2:
      f=[(620000+i*99 if source_id==0 else -130000-i*88) for i in range(4*b,4*b+4)]
      x=choose([a>>8 for a in f],[(-a)>>8 for a in f])
     else:
      f=fs[(b-60)*4:(b-59)*4]
      x=choose(*zip(*(q[2*(source_id-2):2*(source_id-1)] for q in f)))
     assert x==ring[b],(source_id,mode,fx,b,x,ring[b],obs[b])
    print('PASS',('RCA-A','RCA-B','USB-A','USB-B')[source_id],mode,'FX',int(fx),'48 selected samples, 116 complete output blocks unchanged',flush=True)
if __name__=='__main__':exercise()
