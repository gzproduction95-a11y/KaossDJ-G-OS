from verify import *
from pathlib import Path
import csv
def source():
 return ''.join(Path(p+'.S').read_text() for p in ('stream','flux','score'))
def init(a,tap=0):
 raw=bytearray(0x2780);raw[:2880]=context(a)
 struct.pack_into('<6I',raw,2880,a+0xbc0,0,0,0,a+0xfc0,a+0xb80)
 struct.pack_into('<5I',raw,0xb80,a+0xfc0,0,a+0x1be0,a+0x15d0,tap)
 return raw
def harness():
 return asm(f'''.text
 SP.L=0; SP.H=8; P5.L=0; P5.H=4; P0.L=0; P0.H=5;
 R7=0;
each:
 R0=W[P0++] (X); [--SP]=P0; [--SP]=R7;
 CALL stream;
 R7=[SP++]; P0=[SP++]; R7+=1;
 R1=36000 (Z); CC=R1==R7; IF CC JUMP show;
 R1=48000 (Z); CC=R1==R7; IF !CC JUMP each;
show:
 P2=2880 (X); P2=P2+P5; R0=[P2+28];
 .rept 4
 OUTC R0; R0>>=8;
 .endr
 R1=48000 (Z); CC=R1==R7; IF !CC JUMP each;
 R0=0; .short {HALT}
'''+source())
def test(ids):
 code=harness()
 print('kernel bytes',len(asm(source())),flush=True)
 rows=list(csv.DictReader(open('results.csv')))
 with pcm.open('rb') as f:
  for i in ids:
   idx=abs(i);f.seek(96000*idx)
   row=rows[idx];tap=int(row['bpm'])*97 if i<0 else 0; col='slow' if tap else 'cs'
   v=struct.unpack('<II',run(code,[(0x40000,init(0x40000,tap)),(0x50000,f.read(96000))],8))
   y=tuple(int(row[t+col]) for t in ('3','4'))
   assert v==(y[0],y[1] or y[0]),(idx,tap,v,y)
   print(i,tap,v,'PASS',flush=True)
if __name__=='__main__':test(list(map(int,sys.argv[1:])))
