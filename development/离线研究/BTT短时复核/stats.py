import csv
from pathlib import Path
from collections import Counter
def read(p):return list(csv.DictReader(Path(p).open()))
scores=read('scores.csv')
t3=[r for r in read('../../standalone-usb-recording/six/t33/hold-results.csv') if r['signal']!='control' and r['initial_arm']=='0']
btt=[r for r in scores if r['group']=='0']
hold=[r for r in scores if r['group']=='1']
assert len(t3)==len(btt)==160 and len(hold)==72
for a,b in zip(t3,btt):
 assert (a['signal'],a['bpm'],a['offset_eighths'])==(('kick','kick+hat')[int(b['type'])],b['bpm'],b['offset'])
old=[r for r in read('../节拍与输入/hold.csv') if r['mode']=='1']
assert len(old)==72
for a,b in zip(hold,old):
 assert (a['type'],a['bpm'],a['offset'])==(b['pattern'],b['bpm'],b['offset_ms'])
 assert all(abs(float(a['s'+i])-float(b['t'+i]))<=.00051 for i in ('3','4'))
def stats(s):
 for sec in ('s3','s4'):
    pairs=[(float(x[sec]),int(x['bpm'])) for x in s]
    print(sec,len(pairs),'within0.5',sum(abs(r-t)<=.5 for r,t in pairs),'within1',sum(abs(r-t)<=1 for r,t in pairs),'double',sum(abs(r-2*t)<=2 for r,t in pairs),'half',sum(abs(2*r-t)<=1 for r,t in pairs),'no reading',sum(not r for r,t in pairs))
for name,s in [('T3.3',t3),('BTT',btt),('BTT old',hold)]:
 print(name)
 stats(s)
 print('slow 70-75')
 stats([r for r in s if int(r['bpm'])<=75])
for bpm in (70,75,80,90,100,115,120,128,140,174):
 print(bpm,[dict(Counter(round(float(r[t]),2) for r in btt if int(r['bpm'])==bpm)) for t in ('s3','s4')])
for dataset in [btt,hold]:
 for t in ('3','4'):
    for rows in [dataset,[r for r in dataset if int(r['bpm'])<=75]]:
        raw=lambda r:abs(float(r['s'+t])-int(r['bpm']))<=1
        corrected=lambda r:abs(float(r['pick'+t])-int(r['bpm']))<=1
        print('seconds',t,'n',len(rows),'within 1 bpm raw',sum(map(raw,rows)),'corrected',sum(map(corrected,rows)),
              'new errors',sum(raw(r) and not corrected(r) for r in rows),
              'remaining double',sum(abs(float(r['pick'+t])-2*int(r['bpm']))<=2 for r in rows))
for dataset in [btt,hold]:
 for t in ('3','4'):
    for field in ['s','pick']:
        vals=[(float(r[field+t]),int(r['bpm'])) for r in dataset]
        def t33(x):
            whole,tail=divmod(int(x*100),100)
            return whole + (0 if tail<35 else 0.5 if tail<65 else 1)
        print('n',len(vals),t,field,'within0.5',sum(abs(x-y)<=.5 for x,y in vals),'T3.3 rounded within0.5',sum(abs(t33(x)-y)<=.5 for x,y in vals),'exact after round',sum(t33(x)==y for x,y in vals))
