"""The DSP must reject duplicates even when directly fed duplicate wire commands."""
from t5.panel.dsp.check_controller import *
from verify import target
def launch(body,real=False):
    return list(parse(run(fixture(real=real),config()+body+C.halfwords(0x6000,C.HALT),300000000)))
def select(n):
    return uart(0xc6 | ((n-1)<<8))+pump()+C.call(0xb05ebe,0x88400)
def exercise():
    for n in range(1,87):
        # Coalesced, independently serviced and released second contact, and
        # the pad requesting the same program. Neither may steal XY or latch.
        first=1+(n&1)
        second=3-first
        body=start(first,n,5,94)+start(second,n,71,18)+pump()+snapshot()
        body+=xy(second,106,4)+pump()+stop(second)+snapshot()
        body+=start(0,n)+pump()+snapshot()+stop(0)+xy(first,11,83)+pump()+snapshot()
        body+=stop(first)+snapshot()+start(second,n,100,10)+pump()+snapshot()
        rows=launch(body)
        assert [r['mode'] for r in rows]==[3,3,3,3,0,3],(n,rows)
        assert all(r['active']==(0,first+1) for r in rows[:4])
        assert all(r['shadow'][:4]==(n-1,5,94,1) for r in rows[:3])
        assert rows[3]['shadow'][:4]==(n-1,11,83,1)
        assert rows[5]['shadow'][:4]==(n-1,100,10,2)
    print('PASS 86/86 duplicate numbers ignored, no stolen XY, no delayed trigger, reuse after release')
    for n in [1,34,52,66,79,86]:
        alt=75 if n!=75 else 52
        body=select(n)+send(0x5c,127)+pump()+send(0x5f,127)+pump()+send(0x5c,0)+pump()
        body+=start(1,n)+pump()+snapshot()+stop(1)+start(2,alt)+pump()+snapshot()
        body+=select(alt)+snapshot()+select(n)+snapshot()+send(0x5f,0)+pump()+stop(2)+snapshot()
        rows=launch(body,True)
        assert [r['mode'] for r in rows]==[0,2,3,2,0],(n,rows)
        body=start(1,alt)+pump()+start(3,n)+pump()+stop(1)+snapshot()
        body+=start(2,n)+pump()+snapshot()+stop(2)+start(2,alt)+pump()+snapshot()
        rows=launch(body,True)
        assert [r['active'] for r in rows]==[(4,0),(4,0),(4,3)],(n,rows)
        assert [r['mode'] for r in rows]==[0,0,2]
    print('PASS native HOLD, live C6 same and different, primary alone after first release, distinct second admitted')
if __name__=='__main__':
    print('hashes',target()[1].hashes)
    exercise()
