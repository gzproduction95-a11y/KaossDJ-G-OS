from csv import DictReader
from statistics import median
from pathlib import Path
rows=list(DictReader(Path(__file__).with_name('compare.csv').open()))
assert len(rows)==126
for name in dict.fromkeys(d['engine'] for d in rows):
    trials=[r for r in rows if r['engine']==name]
    assert len(set((r['pattern'],r['bpm']) for r in trials))==18
    print(name,trials[0]['init_requested'],max(int(r['run_requested']) for r in trials),median(float(r['cpu_ms']) for r in trials))
    for key in ('t2','t4','t8','t12'):
        vals=[(float(r[key]),int(r['bpm'])) for r in trials]
        print(key,'count, <=1bpm, <=2%, half/double:',sum(t>0 for t,b in vals),sum(abs(t-b)<=1 for t,b in vals),sum(abs(t/b-1)<=0.02 for t,b in vals),sum(min(abs(t/b/k-1) for k in (0.5,2))<=0.02 for t,b in vals))
