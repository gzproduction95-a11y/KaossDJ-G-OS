from pathlib import Path
import sys,hashlib,csv,subprocess,os,struct
pcm=Path(os.environ['PCM'])
ref=list(csv.DictReader(open('../同源比较/paired.csv')))
def build():
 assert hashlib.sha256(pcm.read_bytes()).hexdigest()==Path('../同源比较/pcm.sha256').read_text().strip()
 subprocess.run('clang -O3 -DFEATURES tempo.c -o build/feature'.split(),check=True)
 with pcm.open('rb') as f,open('build/feat','wb') as g:subprocess.run(['build/feature'],stdin=f,stdout=g,check=True)
def score():
 subprocess.run('clang -O3 -DSCORE tempo.c -o build/score'.split(),check=True)
 feat=Path('build/feat').read_bytes()
 data=b''.join(feat[i*6368:(i+1)*6368]+struct.pack('<i',int(row['bpm'])) for i,row in enumerate(ref))
 vals=subprocess.check_output(['build/score'],input=data).decode().splitlines()
 assert len(vals)==len(ref)
 with open('results.csv','w',newline='') as f:
  w=csv.writer(f);w.writerow(['group','type','bpm','offset','3cs','4cs','3slow','4slow','3fast','4fast'])
  for row,v in zip(ref,vals):w.writerow(list(row.values())[:4]+v.split())
 for i in range(5):
  for s in [3,4]:
   errors=[];exact=0
   for row,v in zip(ref,vals):
    if int(row['group'])!=i:continue
    a=int(row['bpm']);u=int(v.split()[s-3]);b=(u+35)//100+0.5*((u+35)%100>=70)
    if a==b:exact+=1
    if abs(a-b)>1:errors.append((row['type'],a,b))
   print(i,s,exact,len(errors),errors[:9])
if __name__=='__main__':
 Path('build').mkdir(exist_ok=True)
 if 'build' in sys.argv:build()
 if 'score' in sys.argv:score()
