import csv
from pathlib import Path
from statistics import median
data=list(csv.DictReader(Path(__file__).with_name('hold.csv').open()))
assert len(data)==144
keys=['t2','t3','t4','t5','t6','t8']
groups=[[r for r in data if r['mode']==str(m)] for m in (0,1)]
for group in groups:
    assert len(set((r['bpm'],r['pattern'],r['offset_ms']) for r in group))==72
    print('mode',group[0]['mode'],'cpu_ms',median(float(r['cpu_ms']) for r in group))
    for key in keys:
        pairs=[(float(r[key]),int(r['bpm'])) for r in group]
        print(key, 'nonzero',sum(bool(x) for x,y in pairs),'within1',sum(abs(x-y)<=1 for x,y in pairs),
              'x2 or /2 within1 after correction',sum(min(abs(2*x-y),abs(x/2-y))<=1 for x,y in pairs))
print('changed readings',sum(a[k]!=b[k] for a,b in zip(*groups) for k in keys))
