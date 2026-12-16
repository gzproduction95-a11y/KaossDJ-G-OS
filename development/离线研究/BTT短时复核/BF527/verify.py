from pathlib import Path
import os,struct,sys
from check_dsp_mix import make_elf,ENTRY,HALT,run_elf
from check_duplex_dsp import OPTIONS
from envlab import SIM
from side import asm
from tables import window,rev,tw
table=window+[v//2 for v in rev]+tw
from test import pcm,ref
def context(a=0x40000):
 return struct.pack('<16I',*([0]*9),a+1088,a+64,a+576,a+1600,a+2624,0,0)+struct.pack('<768h',*table)+bytes(1024+256)
def run(code,regions,n):
 image=make_elf([('.text',ENTRY,code)]+[('.s%d'%j,a,b) for j,(a,b) in enumerate(regions)])
 return run_elf(SIM,OPTIONS[:-1]+['--watch-cycles-break=150000000'],image,n)
def harness(count):
 return asm(f'''.text
 SP.L=0x0; SP.H=0x8;
 P5.L=0; P5.H=4;
 P0.L=0; P0.H=5;
 R0={count} (X);
frame:
 [P5+4]=P0; [--SP]=R0; [--SP]=P0;
tick:
 CALL flux;
 R0=[P5]; CC=R0==0; IF !CC JUMP tick;
 R0=[P5+28]; R1=[P5+32];
 .rept 4
 OUTC R0; R0>>=8;
 .endr
 .rept 4
 OUTC R1; R1>>=8;
 .endr
 P0=[SP++]; R0=[SP++];
 P0+=60; P0+=60;
 R0+=-1; CC=R0==0; IF !CC JUMP frame;
 R0=0; .short {HALT}
'''+Path('flux.S').read_text())
def check(ids,count):
 code=harness(count);expected=Path('build/feat').read_bytes()
 with pcm.open('rb') as f:
  for idx in ids:
   f.seek(96000*idx); raw=f.read(96000)
   out=run(code,[(0x40000,context()),(0x50000,raw)],8*count)
   exp=expected[idx*6368:idx*6368+8*count]
   for i,(a,b) in enumerate(zip(struct.iter_unpack('<ii',out),struct.iter_unpack('<ii',exp))):
    assert a==b,(idx,i,a,b)
   print(idx,count,'frames bit exact',flush=True)
if __name__=='__main__':check(list(map(int,sys.argv[2:])),int(sys.argv[1]))
