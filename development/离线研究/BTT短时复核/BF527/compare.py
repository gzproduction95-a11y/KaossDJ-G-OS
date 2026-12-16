from pathlib import Path
import csv
def q(z):
 a,r=divmod(int(z)+35,100)
 return a+.5*(r>=70)
def read(name):return list(csv.DictReader(Path(name).open()))
r=read('results.csv')
orig=read('../同源比较/paired.csv')
assert len(r)==len(orig)==313
for f in ('results.csv','holdout.csv','tempo.c','tables.h'):
 assert Path(f).read_bytes()==(Path('reference')/f).read_bytes(),f
for s in ('3','4'):
 vals=[]
 for row,x in zip(r,orig):
  assert list(row.values())[:4]==list(x.values())[:4]
  if row['group']=='4':continue
  t=int(row['bpm'])
  vals.append([abs(v-t) for v in [float(x['fw'+s]),q(float(x['b'+s])*100+1e-7),q(float(x['p'+s])*100+1e-7),q(row[s+'cs']),q(row[s+'slow']),q(row[s+'fast'])]])
 print(s,'sec T3.3, BTT, BTT+guide, fixed, fixed with hint -3%, fixed with hint +3%')
 for threshold in (0,.5,1):
  print('within',threshold,'of',len(vals),[sum(v<=threshold for v in column) for column in zip(*vals)])
 print('versus BTT raw, gained/lost',sum(v[1]>1>=v[3] for v in vals),sum(v[3]>1>=v[1] for v in vals))
print('reference result CSVs unchanged')
