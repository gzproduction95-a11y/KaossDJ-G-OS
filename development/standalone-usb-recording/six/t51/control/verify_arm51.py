"""Exercise the final volatile candidate. Store only test transcripts."""
import sys
from pathlib import Path
from candidate51 import isolated,candidate,T5
from verify import target
from replay_panel import read,replay
from watch_midi import scenario
from run51 import review
from t5.storage import regression
from hashlib import sha256
if __name__=='__main__':
    rows=read()
    old=target()[1]
    assert old.vsb==next(T5.glob('*.vsb')).read_bytes() and old.dsp==next(T5.glob('*.bin')).read_bytes()
    scenario(old,rows)
    base=replay(old,rows)
    with isolated():
        b,c=candidate()
        print('Combined',c.hashes)
        scenario(c,rows,True)
        now=replay(c,rows)
        assert all(x==base[0] for x in now+base)
        print('PASS 2211 physical readings; synthetic transport keys. UART',sha256(base[0]).hexdigest())
        review(b,c,['raw','tempo',*regression.SUITES])
