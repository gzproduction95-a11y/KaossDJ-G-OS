"""Feed the same 12 kHz PCM into the T3.3 metering routine. No device access."""
from pathlib import Path
import csv,sys,hashlib
from unittest.mock import patch
from functools import lru_cache
import test_meter_33 as mt
from test_meter_33 import Desk,TAP,ADDR,m,init,runbuf,expected
from release import FINAL,VSB,BIN
here=Path(__file__).resolve().parent
x=Path(sys.argv[1]).read_bytes()
assert hashlib.sha256(x).hexdigest()==(here/'pcm.sha256').read_text().strip()
rows=list(csv.DictReader((here/'btt.csv').open()))
assert len(x)==len(rows)*96000 and len(rows)==313
init()
assert (FINAL/VSB).read_bytes()==m.vsb and (FINAL/BIN).read_bytes()==m.target
d=Desk();c=d.c;c.hook_del(d.stack)
with patch.object(mt,'assemble',lru_cache(None)(mt.assemble)),(here/'paired.csv').open('w') as f:
    writer=csv.writer(f)
    writer.writerow([*rows[0].keys(),'raw2','fw2','raw3','fw3','raw4','fw4'])
    for idx,row in enumerate(rows):
        data=x[idx*96000:(idx+1)*96000]
        frame=bytearray(16*48000)
        deck=m.A if idx%2==0 else m.B
        ofs=2 if deck==m.A else 10
        for ch in (ofs,ofs+4):
            frame[ch::16]=data[::2]
            frame[ch+1::16]=data[1::2]
        d.keys(TAP);d.keys(TAP|deck);d.service(200)
        assert m.word(c,ADDR+36)==0 and m.word(c,ADDR+32)==0
        pos=0;out=[]
        for i in (2,3,4):
            end=i*192000
            runbuf(c,bytes(frame[pos:end]),False)
            raw=m.word(c,ADDR+32)
            out += [raw/100,expected(raw)/100]
            pos=end
        d.keys(0);d.service(16200)
        if out[-1]:assert d.bpm()==int(out[-1]*100)
        writer.writerow([*row.values(),*out])
        if (idx+1) in (80,160,232,248,308,313):
            print('processed',idx+1);f.flush()
