"""Drive 16 physical slots in both USB layouts through the actual ARM panel.
Replay their wire bytes on both DSPs with the native poll regression.
"""
from nv import Model, report, mask, A_KEYS, B_KEYS, inherited
from build59 import base
from waits import run, select_image, panel

def capture(n):
    dev=Model(n)
    d=dev.d
    keys=[mask(q,k) for q in (A_KEYS,B_KEYS) for k in ('Play','Sync','Cue')]
    keys+=[mask(q,'Shift') for q in (A_KEYS,B_KEYS)]
    d.program(1)
    d.run(0xa566)
    for offset,fx in enumerate((42,17,52,14,34,42,63,48)):
        dev.update(8+offset,fx)
    dev.tick(35)
    result=[]
    for slot,fx in enumerate(dev.slots()):
        wheels=[0,0]
        key=0
        if slot<8:wheels[slot//4]=((93,102)[slot//4]+64*(slot%4))%255
        else:key=keys[slot-8]
        d.clear()
        report(d,key,wheels)
        on=bytes(d.wire)
        d.clear()
        report(d)
        off=bytes(d.wire)
        owner=1+slot//4 if slot<8 else slot-5 if slot<14 else 0
        assert (on,off)==panel(owner,fx),(slot,on.hex(),off.hex())
        result.append((owner,fx,(on,off)))
    print('panel',n,'outputs, ARM captured',len(result),'slots',dev.slots().hex())
    return result

with base.isolated():
    b,c=base.candidate()
    print('target',c.hashes)
    with inherited(c):
        four,six=capture(4),capture(6)
        assert four==six
    for old in (True,False):
        select_image(b,c,old)
        for i,(owner,fx,packets) in enumerate(four):
            outcome=run(owner,fx,old=old,wire=packets)
            print('2.0.1' if old else '2.0.2','slot',i,'fx',fx,'->',outcome)
        print('PASS',('2.0.1 all 16 stalled' if old else '2.0.2 all 16 returned, released, cleared loading and ramp'))
    print('PASS four and six output physical slot messages equal, before vs after all 16')
