"""Audio-only checks; virtual GNU Blackfin. Do not access hardware."""
from candidate51 import candidate,isolated
from delay import measure
import json,sys
import verify,joint
from pathlib import Path
def align(c):
    n=0
    for doc in ['measurement','armed_rca','touched','cutoffs']:
        old=json.loads((measure.HERE/(doc+'.json')).read_text())['version']['T5']
        for row in old['cases']:
            result=measure.trial(c.dsp,row['deck'],row['transport'],row['route'])
            assert result==row, (doc,row['deck'],row['transport'],row['route'])
            n+=1
    print('PASS raw, record, four/six, filter: all T5 channel hashes and lag fields preserved',n)
def series():
    verify.check_copy()
    for x,y,frames in [(52,75,2048),(75,52,2048),(1,34,2048),(34,1,2048),(33,79,32768),(79,33,32768)]:
        joint.joint(x,y,3,frames)
    print('PASS six native series pairs')
if __name__=='__main__':
    with isolated():
        b,c=candidate()
        print('Combined',c.hashes)
        if 'align' in sys.argv:align(c)
        if 'series' in sys.argv:series()
