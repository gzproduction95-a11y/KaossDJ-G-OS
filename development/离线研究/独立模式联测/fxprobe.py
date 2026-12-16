"""Drive the original preset loader and touch routine in the control-only CPU fixture."""
from envlab import ROOT,SIM
from unittest.mock import patch
from struct import unpack_from
import sys
sys.path.insert(0,str(ROOT/'效果器分析'))
import check_dub_echo as d
from read_fx import INDEX,COUNT,SIZE,extract_region,dsp
from monitor import raw
def observe(f,n,events,hold=False,bpm=12000):
    addr,=unpack_from('<I',extract_region(raw,2,INDEX,COUNT*4),4*(n-1))
    preset=extract_region(raw,2,addr,SIZE)
    assert preset==f.sections[0xad3000][addr-0xad3000:addr-0xad3000+SIZE]
    assert b'Looper' in preset[1:17]
    original=dsp.call
    def select(a,r0=None):
        if a==0xadee8c:
            assert r0==51
            r0=n-1
        return original(a,r0)
    with patch.object(dsp,'call',select):
        return [tuple(row[13:15]) for row in f.run(events,hold=hold,bpm=bpm)]
if __name__=='__main__':
    f=d.Fixture(SIM)
    for n in range(66,87):
        print(n,observe(f,n,[(51,82,0),(51,82,1),(62,80,1),(62,80,0)]))
