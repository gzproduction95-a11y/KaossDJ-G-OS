"""Final-pair test adapter. Legacy gestures need a running 1 ms timer
and the auto-BPM decision now occurs while the chord is down."""
from build54 import candidate,isolated
from t5.storage import regression
from t5.panel import check_panel
from unittest.mock import patch
import sys
def panel(c):
    old=check_panel.PanelDesk.time
    def timed(d,t):
        old(d,t)
        if t in (2500,6400):d.run(0xeb44)
    with patch.object(check_panel.PanelDesk,'time',timed):
        regression.run(c,('panel',))
def review(b,c,items):
    print('T5.4',c.hashes,flush=True)
    regression.verify_fixture(c,b.blocks,b.patches)
    for name in items:
        print('running',name,flush=True)
        if name=='busy':
            from busy_panel import probe
            probe(c,True)
        elif name=='raw':
            from raw_panel import run
            run(c,guard=True)
        elif name=='align':
            from verify_dsp51 import align
            align(c)
        elif name=='panel':panel(c)
        elif name=='snap':
            from bpm52 import snap
            with regression.inherited(c) as previous:snap(previous,c)
            print('PASS T5 suite snap')
        elif name=='midi':
            from accept51 import midi
            from build54 import T51
            from dataclasses import replace
            prev=replace(c,vsb=next(T51.glob('*.vsb')).read_bytes(),dsp=next(T51.glob('*.bin')).read_bytes())
            for mode in (0,1):assert midi(prev,True,mode)==midi(c,False,mode)
        elif name=='btt':
            from bpm52 import btt
            with regression.inherited(c):btt(c)
            print('PASS T5 suite btt')
        else:regression.run(c,(name,))
        print('verified',name,flush=True)
    print('PASS candidate verification complete',flush=True)
if __name__=='__main__':
    from storage54 import tests
    with isolated():
        b,c=candidate()
        with tests(c):review(b,c,sys.argv[1:])
