import csv
from pathlib import Path
from collections import Counter
def rows(p):
    with open(p) as f:return list(csv.DictReader(f))
data=rows('paired.csv')
assert len(data)==313
def quant(x):
    q,d=divmod(int(x*100+1e-7),100)
    return q+(0 if d<35 else .5 if d<65 else 1)
def read(r,source,sec,rounded=True):
    x=float(r[source+str(sec)])
    return quant(x) if rounded else x
for r in data:
    for t in ('2','3','4'):
        assert read(r,'raw',t)==float(r['fw'+t])
orig=[r for r in rows('../../../standalone-usb-recording/six/t33/hold-results.csv') if r['initial_arm']=='0' and r['signal']!='control']
assert len(orig)==160
for a,b in zip(orig,data):
    assert a['bpm']==b['bpm'] and a['offset_eighths']==b['offset']
    assert all(float(a['s'+i])==float(b['fw'+i]) for i in ('3','4'))
def group(i):
    return [r for r in data if int(r['group'])==i]
def sub(g,field,values):return [r for r in g if int(r[field]) in values]
sets={'simple':group(0),'mixed':group(1),'demo':group(2),'slow':sub(group(0),'bpm',[70,75]),'mixed70':sub(group(1),'bpm',[70]),'fast':sub(group(0),'bpm',[140,174]),'simple80-128':sub(group(0),'bpm',[80,90,100,115,120,128]),'mixed4x4':sub(group(1),'type',[0]),'syncopated':sub(group(1),'type',[1]),'sparse':sub(group(1),'type',[2])}
for db in range(0,31,6): sets['db-'+str(db)]=sub(group(3),'type',[db])
with open('summary.csv','w') as f:
    writer=csv.writer(f)
    writer.writerow(('group','n','seconds','engine','exact','within0.5','within1','missing','wrong_gt1','double','half','raw_within0.5','raw_within1','median_abs_error_if_reading'))
    for name,rs in sets.items():
        for t in (2,3,4):
            pair=[]
            for source in ('raw','p'):
                vals=[(read(r,source,t),int(r['bpm']),read(r,source,t,False)) for r in rs]
                errors=[abs(x-y) for x,y,_ in vals if x]
                exact=sum(e==0 for e in errors)
                half=sum(e<=.5 for e in errors)
                one=sum(e<=1 for e in errors)
                missing=len(rs)-len(errors)
                wrong=len(errors)-one
                double=sum(abs(x/2-y)<=1 for x,y,_ in vals)
                slow=sum(abs(x*2-y)<=1 for x,y,_ in vals)
                from statistics import median
                writer.writerow((name,len(rs),t,source,exact,half,one,missing,wrong,double,slow,sum(abs(z-y)<=.5 for x,y,z in vals),sum(abs(z-y)<=1 for x,y,z in vals),median(errors) if errors else ''))
                pair.append((exact,half,one,missing,wrong,double,slow))
            if t>2 or name in ('simple','mixed'):print(name,len(rs),t,*pair)
for r in group(4):
    print('no beat',r['type'],[read(r,'raw',s) for s in (3,4)],[read(r,'p',s) for s in (3,4)])
for g in (0,1,2):
    for src in ('raw','p'):
        both=[(read(r,src,3),read(r,src,4)) for r in group(g) if read(r,src,3)*read(r,src,4)>0]
        print('3/4 both,changed>1',g,src,len(both),sum(abs(a-b)>1 for a,b in both))
# Isolate effect of the same correction on both algorithms without changing firmware.
def pick(x,g):
    if x and g:
        if abs(x/2-g)<.04*g:return x/2
        if abs(x*2-g)<.04*g:return x*2
    return x
with open('correction.csv','w') as f:
    w=csv.writer(f)
    w.writerow(('group','n','seconds','T3.3','T3.3+guide','BTT','BTT+guide','both_agree_use_T3.3'))
    for name in ('simple','mixed','demo','slow','fast','mixed70'):
        for sec in ('3','4'):
            vals=[]
            for r in sets[name]:
                bpm=int(r['bpm'])
                a,b,g,p=(float(r[s+sec]) for s in ('raw','b','g','p'))
                assert abs(pick(b,g)-p)<1e-6
                vals.append([abs(quant(v)-bpm) for v in (a,pick(a,g),b,p,(a if a and p and abs(a-p)<=1 else p))])
            for thr in (1,.5,0):
                scores=[sum(v<=thr for v in col) for col in zip(*vals)]
                if thr==1:w.writerow((name,len(vals),sec,*scores))
                if sec=='4' and name in ('simple','mixed','demo'): print(name,thr,scores)
