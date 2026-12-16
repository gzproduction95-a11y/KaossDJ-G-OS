"""Analyse stored BTT readings. The optional reference is manual, never inferred from a label."""
import csv,random
from envlab import HERE
from controls import Desk,RATE,choose

def readout(d,values):
    for raw in values:d.estimate(raw)

def hold(d,k,values,first='tap',start=0):
    d.key('tap',1,start)
    d.key(k,1,start+100)
    readout(d,values)
    end=start+len(values)*RATE+100
    d.key(first,0,end)
    assert d.measuring is None
    d.measure(255,True)
    d.key(k if first=='tap' else 'tap',0,end+200)
    assert not d.events and not d.taps

def check():
    groups={}
    with (HERE/'input_results.csv').open() as f:
        for r in csv.DictReader(f):
            key=tuple(int(r[k]) for k in ('deck','srcA','srcB','fx'))
            values=groups.setdefault(key,[])
            assert int(r['seconds'])==1+len(values)
            values.append(float(r['estimated']))
    assert len(groups)==16
    for (deck,a,b,fx),values in groups.items():
        assert len(values)==6 and values==groups[deck,a,b,1-fx]
        expected=((90,128)[a],(115,140)[b])[deck]
        for release in ['tap','AB'[deck]]:
            for n in (2,6):
                d=Desk()
                for k,v in zip('AB',[a,b]):
                    if v:
                        for i,c in enumerate(['mode',k,k,'mode']):d.key(c,i<2,100*i)
                assert d.usb==[a,b]
                hold(d,'AB'[deck],values[:n],release,1000)
                assert abs(d.tempo-(expected if n==6 else 120))<=1 and d.usb==[a,b]
    for mode in ('Aut','In'):
        d=Desk();d.change(mode);d.midi(0,250)
        d.key('tap',1,0);d.key('B',1,1)
        for i in range(241):d.midi(i*1200,248)
        readout(d,groups[1,0,1,1])
        d.key('B',0,288001);d.key('tap',0,288002)
        assert d.tempo==100 and abs(d.local-140)<=1
        d.expire(320000)
        assert d.tempo==100 and d.external is None and not d.emit_until(330000)
    print('PASS 16 synthetic pre-FX selections, either release order, 2s/6s, external clock priority and expiry')
    rows=list(csv.DictReader((HERE.parent/'节拍与输入/hold.csv').open()))
    rows=[r for r in rows if r['mode']=='1']
    assert len(rows)==72
    for col in ('t3','t4','t5','t6','t8'):
        for error in (None,-.03,.03):
            ok=0
            for r in rows:
                bpm=int(r['bpm'])
                ref=None
                if error is not None:
                    # A person already knows the approximate tempo. This only tests octave selection.
                    d=Desk()
                    for i in range(4):
                        t=round(i*60*RATE/(bpm*(1+error)))
                        d.key('tap',1,t);d.key('tap',0,t+1000)
                    ref=d.tempo
                ok+=abs(choose(float(r[col]),ref)-bpm)<=1
            print(col,'tap error',error,'within 1 BPM',ok,'/ 72')
    # Feed actual key presses, no externally supplied reference or forced lock.
    rng=random.Random(4301)
    for aid in ('none','slow','fast','jitter','stale'):
        stats=[]
        for secs in (4,6,8):
            ok=0
            for i,r in enumerate(rows):
                d=Desk();t=0
                bpm=int(r['bpm'])
                if aid!='none':
                    for j in range(4):
                        error={'slow':-.03,'fast':.03,'jitter':rng.uniform(-.05,.05),'stale':0}[aid]
                        if j:t+=round(60*RATE/(bpm*(1+error)))
                        d.key('tap',1,t);d.key('tap',0,t+1100)
                t+=RATE*(4 if aid=='stale' else .5)
                d.key('tap',1,t);deck='AB'[i%2];d.key(deck,1,t+1400)
                assert (d.scan_ref is None)==(aid in ('none','stale'))
                for sec in (2,3,4,5,6,8):
                    if sec<=secs:d.estimate(float(r['t'+str(sec)]))
                # Count a retained manual tempo as a miss if automatic lock failed.
                locked=d.candidate is not None
                d.key(deck,0,t+secs*RATE);d.key('tap',0,t+secs*RATE+100)
                assert not d.taps and d.scan_ref is None and not d.events
                ok+=locked and abs(d.tempo-bpm)<=1
            stats.append(ok)
        if aid in ('fast','slow'):assert stats==[72,72,72],stats
        print('Actual key model, locks within 1 BPM at 4/6/8s',aid,stats)
    assert choose(92,124)==92 and choose(87,None)==87
if __name__=='__main__':check()
