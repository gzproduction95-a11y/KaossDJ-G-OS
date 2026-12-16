"""Run the actual T5 Blackfin allocator and VDK bootstrap before task dispatch."""
from headers import buf
from extract_dsp_region import extract_region as read
from verify_fx import C,fx
from envlab import SIM
import struct,tempfile,subprocess,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
STACK=0xff904600
TOP=0xff908000
NEW=0xff906c00
SIZE_AT=0xe82414
def boot(bound=NEW,probe=True,patches=(),extra=b'',file=buf):
 guard=bytes((i*91+3)&255 for i in range(TOP-bound))
 g={a:bytearray(read(file,2,a,z-a)) for a,z in [(4,0x3100),(0xad3a60,0xb27150),(0xe80000,0xea1754),(0xff800000,0xff803fa0),(0xff900000,0xff903f70),(0xffa00000,0xffa0c000)]}
 for a,z in [(SIZE_AT,struct.pack('<I',bound-STACK-1)),*patches]:
  for k,x in g.items():
   if k<=a and a+len(z)<=k+len(x):x[a-k:a-k+len(z)]=z;break
  else:raise ValueError(hex(a))
 if guard:g[bound]=guard
 code=C.constant(14,STACK-128)+fx.absolute_write(0x5ff00,2)+C.call(0xea0858)+C.call(0xffa070bc)+extra+fx.absolute_write(0x5ff00,0)
 code+=C.readout(((0xff8030dc,4),(0xff803990,32),(STACK,TOP-STACK)))+C.halfwords(0x6000,C.HALT)
 elf=C.make_elf([('.entry',C.ENTRY,code)]+[(f'.a{a:x}',a,z) for a,z in g.items()])
 opts=C.SIM_OPTIONS[:-1]+('--watch-cycles-break=400000','--memory-region=0xffc00000,0x10000','--memory-region=0xffe00000,0x10000')
 with tempfile.TemporaryDirectory(dir=HERE) as tmp:
  path=Path(tmp)/'boot.elf';path.write_bytes(elf)
  out=subprocess.run([HERE/'trace-run' if probe else SIM,*opts,str(path)],capture_output=True,timeout=30)
 if out.returncode!=0:
  print('exit',out.returncode,'stdout',out.stdout[-100:],'err',out.stderr[-650:]);return None
 if guard:assert out.stdout[-len(guard):]==guard
 print('pass',hex(bound),out.stdout[:36].hex(),len(out.stdout))
 return out.stdout,out.stderr
if __name__=='__main__':boot()
