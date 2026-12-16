"""Read-only T3.3 benchmark. Compare normal and initially armed meter RAM in Unicorn only."""
import test_meter_33 as mt
from test_meter_33 import Desk, TAP, ADDR, m, buf, init, runbuf, expected, pack
from drums_33 import drum
from release import FINAL,VSB,BIN
from functools import lru_cache
from collections import Counter
from pathlib import Path
from unittest.mock import patch
import csv
def run():
 init()
 assert m.vsb==(FINAL/VSB).read_bytes() and m.target==(FINAL/BIN).read_bytes()
 d=Desk()
 c=d.c
 c.hook_del(d.stack)
 out=[]
 def measure(data,arm,deck):
    d.keys(TAP);d.keys(TAP|deck);d.service(200)
    assert m.word(c,ADDR+36)==0 and m.word(c,ADDR+32)==0
    if arm:c.mem_write(ADDR+36,pack('<I',1))
    pos=0; readings=[]
    for end in (3,4):
        runbuf(c,data[pos:end*192000],False)
        pos=end*192000
        readings.append(expected(m.word(c,ADDR+32))/100)
    d.keys(0);d.service(16200)
    if readings[-1]:assert d.bpm()==int(readings[-1]*100)
    return readings
 with patch.object(mt,'assemble',lru_cache(None)(mt.assemble)):
    for typ in ('kick','kick+hat'):
        for tempo in (70,75,80,90,100,115,120,128,140,174):
            if typ=='kick':track=buf(tempo,tempo,0,5)
            else:track=b''.join(pack('<4i',v,-v,v,-v) for v in (drum(tempo,i)<<16 for i in range(60000)))
            for phase in range(8):
                off=round(phase/8*720000/tempo)*16
                data=track[off:off+4*192000]
                for arm in (0,1):
                    values=measure(data,arm,m.A if phase%2==0 else m.B)
                    out.append((typ,tempo,phase,arm,*values))
        print(typ,'complete')
    for kind in (0,-1,-2,-3,-4):
        for arm in (0,1):
            out.append(('control',kind,0,arm,*measure(buf(kind,kind,0,4),arm,m.B)))
 with Path('hold-results.csv').open('w') as f:
    w=csv.writer(f);w.writerow(('signal','bpm','offset_eighths','initial_arm','s3','s4'));w.writerows(out)
 for tempo in (70,75,80,90,100,115,120,128,140,174,None):
    counts=[]
    for arm in (0,1):
        for i in (4,5):
            take=[r for r in out if r[0]!='control' and r[3]==arm and (tempo is None or r[1]==tempo)]
            counts.append((sum(abs(r[i]-r[1])<=.5 for r in take),sum(r[i]==0 for r in take),sum(r[i]!=0 and abs(r[i]-r[1])>.5 for r in take)))
    print(tempo,counts)
 print('controls', [r for r in out if r[0]=='control' and any(r[4:])])
if __name__=='__main__':run()
