import csv
def snapped(v):
 x=int(v);a,r=divmod(x+35,100)
 return a+0.5*(r>=70)
for file,key in [('results.csv','group'),('holdout.csv','case')]:
 rows=list(csv.DictReader(open(file)))
 print(file,'±1 BPM after T3.3 rounding, or no update when target=0')
 for g in range(5):
  samples=[r for r in rows if int(r[key])==g]
  print(g,len(samples),{c:sum(abs(snapped(r[c])-float(r['bpm']))<=1 for r in samples) for c in list(rows[0])[4 if key=='group' else 3:]})
