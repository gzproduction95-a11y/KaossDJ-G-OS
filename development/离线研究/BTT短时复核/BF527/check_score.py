"""Batch native score replay on the same clipped onset envelopes."""
from verify import *
import csv
def program(count):
 return asm(f'''.text
 SP.L=0; SP.H=8; P5.L=0; P5.H=4;
 P0.L=0; P0.H=5; R7={count} (X);
each_score:
 R0=[P0++]; [P5+4]=R0;
 R0=[P0++]; [P5+16]=R0;
 [P5]=P0;
 R0=0; [P5+20]=R0;
 [--SP]=P0; [--SP]=R7;
next_step:
 CALL score;
 R0=[P5+20]; R1=861 (X); CC=R0<R1; IF CC JUMP next_step;
 R0=[P5+40];
 .rept 4
 OUTC R0; R0>>=8;
 .endr
 R7=[SP++]; P0=[SP++]; P1=1592 (X); P0=P0+P1;
 R7+=-1; CC=R7==0; IF !CC JUMP each_score;
 R0=0; .short {HALT}
'''+Path('score.S').read_text())
def check(ids):
 print('score',len(asm(Path('score.S').read_text())),flush=True)
 expected=list(csv.DictReader(open('results.csv')))
 feat=Path('build/feat').read_bytes()
 cases=[]
 for i in ids:
  row=expected[i]
  xs=[min(2047,(x*3+y)>>3) for x,y in struct.iter_unpack('<ii',feat[i*6368:(i+1)*6368])]
  xs[0]=0
  for n,sec in ((570,'3'),(770,'4')):
   for tap,name in [(0,'cs'),(int(row['bpm'])*97,'slow'),(int(row['bpm'])*103,'fast')]:
    cases.append((struct.pack('<2I796H',n,tap,*xs),int(row[sec+name]),(i,n,tap)))
 ctx=struct.pack('<4I',0,0,0x42000,0x43000)+bytes(48)
 for j in range(0,len(cases),32):
  batch=cases[j:j+32]
  v=run(program(len(batch)),[(0x40000,ctx),(0x50000,b''.join(c[0] for c in batch))],len(batch)*4)
  for (actual,),(_,want,key) in zip(struct.iter_unpack('<I',v),batch):
   assert actual==want,(key,actual,want)
 print('PASS',len(cases),'score calls bit-exact',flush=True)
if __name__=='__main__':check(list(map(int,sys.argv[1:])) or range(len(ref)))
