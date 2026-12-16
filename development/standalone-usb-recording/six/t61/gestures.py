"""Take back the same physical pad once after an echo on either wheel or a key."""
import audio, waits
from first import base,trial,check,cc,fields,state,W,select,bind,start,pump,stop,C,prepare

def pedal():
    im,put,code=prepare()
    jump,im[waits.HANDLER]=waits.fixture(12)
    put(waits.WAIT,jump);im[waits.LOG]=bytes(16)
    code+=select(1)+pump()+bind(1)+waits.play(128)+cc(12,85)+cc(13,35)+cc(0x6e,127)
    sample=waits.play(96)+C.readout(fields)
    # Wheel and shortcut coordinates must not appear as native pad messages.
    on=start(1,52,36,40)+pump()+bind(52)
    edge=cc(0x5c,127)
    end=cc(0x5c,0)
    ops=[(on+audio.move(1,5,94)+pump(),(85,35,0,0)),
         (stop(1)+cc(0x5f,127)+cc(13,30),(85,30,0,127)),
         (edge+bind(1)+cc(12,14),(14,30,127,127)),
         (cc(0x5f,0)+cc(13,31),(14,31,127,0)),
         (on+cc(12,23)+cc(13,32),(23,32,127,0)),
         (stop(1)+bind(1)+cc(13,33),(23,33,127,0)),
         (end,(23,33,0,0)),
         (on+stop(1)+cc(0x5f,127)+cc(0x5f,0),(23,33,0,0)),
         (cc(12,18)+edge+bind(1)+cc(13,35),(18,35,127,0)),
         (end,(18,35,0,0))]
    for activity,_ in ops:code+=activity+sample
    result=audio.execute(im,code+C.halfwords(0x6000,C.HALT),450000000)
    assert len(result)==W*len(ops)
    for i,(_,expected) in enumerate(ops):
        row=result[W*i:W*(i+1)]
        assert (*row[40:43],row[45])==expected,(i,state(row))
        assert row[14:16]==bytes(2) and row[-4:]==bytes(4)
        assert bool(row[37])==(i in (1,7))
        assert bool(row[46:48]!=bytes(2))==(i not in (1,6,7,9)),(i,state(row))
    print('PASS borrowed XY isolation, Hold changes in tail, pad held across wheel release, physical up')
if __name__=='__main__':
    with base.isolated():
        audio.b,audio.c=base.candidate()
        print('target',audio.c.hashes)
        pedal()
        for n in range(1,87):
            src=(1,2,3,4,5,6,7,8,0)[(n-1)%9]
            tail=52 if n!=52 else 58
            rows=trial(src,tail,n,prints=False)
            check(rows)
            assert rows[4][40:43]==bytes((16,30,127)) and rows[5][40:43]==bytes((16,31,127))
            assert rows[3][5]+1==n and not rows[3][37]
            assert rows[6][42]==0 and rows[12][42]==0
            print('PASS central preset',n,'from',src,tail)
        print('PASS all 86 first pad gestures, one-axis motion, hold and repeat')
