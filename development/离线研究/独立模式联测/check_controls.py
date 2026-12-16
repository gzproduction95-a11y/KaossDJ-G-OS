from envlab import HERE
from controls import Desk,MODES,RATE
from fxprobe import d,observe,SIM
import json,random
def check():
    panels=json.loads((HERE/'panel_events.json').read_text())
    ids={27:'mode',23:'tap',43:'A',90:'B',61:'fxA',108:'fxB'}
    for k,row in panels.items():
        for inverse in (False,True):
            a=Desk()
            events=row['events'][:]
            if inverse and len(events)==4:events[2:]=reversed(events[2:])
            for i,(code,v) in enumerate(events):a.key(ids[code],bool(v),i*1200)
            assert not a.events and not a.keys and a.measuring is None
            assert a.usb==[k=='mode+A',k=='mode+B']
            assert a.fx==a.fx_led==[k!='fxA',k!='fxB']
            assert a.mode==('In' if k=='mode+tap' else 'Aut')
    for boot in ('Controller','IPL','USb'):
        a=Desk(boot);a.key('mode',1,0);a.key('A',1,1);a.midi(0,0xfa)
        assert not any(a.usb+a.fx) and not a.playing
    for n in range(1,5):
        a=Desk();a.key('mode',1,0)
        for k in range(n):
            a.key('tap',1,k*2000+1);a.key('tap',0,k*2000+900)
            assert a.mode=='Aut' and not a.emit_until(10000)
        a.key('mode',0,12000)
        assert a.mode==MODES[n%4]
    a=Desk()
    a.key('tap',1,0);a.key('tap',0,48000)
    assert not a.taps and a.tempo==120
    for k in range(4):
        t=60000+k*32000
        a.key('tap',1,t);a.key('tap',0,t+2000)
    assert a.tempo==90
    for k,(step,want) in enumerate([(1,180),(1,180),(-1,90)]):
        t=160000+k*3000
        a.key('tap',1,t);a.turn(step,t+10);a.turn(step,t+15);a.key('tap',0,t+100)
        assert a.tempo==want
    a.turn(1,180000);assert a.tempo==91
    for k in ('A','B'):
        a=Desk();a.key('tap',1,0);a.key(k,1,100)
        a.measure(144,True);a.measure(50,False);a.key(k,0,12000);a.measure(100,True)
        a.key('tap',0,18000)
        assert a.tempo==144 and a.fx==[1,1] and a.usb==[0,0] and not a.events
    for bpm in (70,90,120,128,140,174):
        a=Desk(bpm=bpm);a.change('Out')
        pulse=a.emit_until(0)+a.emit_until(60*RATE-1)
        assert len(pulse)==24*bpm and all(v==248 and abs(t-i*120000/bpm)<=.51 for i,(t,v) in enumerate(pulse))
        a.midi(60*RATE,0xfa);assert not a.playing
        b=Desk();b.midi(0,0xfa)
        for t,status in pulse[:49]:b.midi(t,status)
        assert abs(b.tempo-bpm)<.02
    # Without Start/SPP a stream supplies tempo, not a downbeat.
    a=Desk()
    for i in range(49):a.midi(i*1000,248)
    a.touch(48200,1,2)
    assert a.external==120 and a.events==[(48200,'on',(1,2))]
    # The scheduled event must follow the real 24th tick even with timestamp jitter.
    rng=random.Random(581)
    for bpm in (70,90,120,128,140,174):
        a=Desk();a.midi(0,250)
        ticks=[0]+[round(i*120000/bpm)+rng.randint(-45,45) for i in range(1,241)]
        for i,t in enumerate(ticks):
            if i>=48 and i%24==0:
                a.touch(t-150,16,19)
                assert a.pending==67
            a.midi(t,248)
            if i>=48 and i%24==0:
                assert a.events[-1]==(t,'on',(16,19))
                a.touch(t+1,16,19,False)
    a=Desk()
    for i,k in enumerate(('tap','A','B')):a.key(k,1,i)
    assert a.measuring=='A'
    for i,k in enumerate(('B','tap','A')):a.key(k,0,i+10)
    assert not a.events and not a.keys and not a.measuring
    a.key('A',1,100);a.key('A',0,120)
    assert a.events==[(100,'mute','A')]
    print('PASS F8-only fallback, jittered 24 PPQN x 6 tempos, both deck keys, standalone mute')
    a=Desk();a.change('OFF');a.midi(0,0xfa)
    assert not a.playing and not a.emit_until(0)
    for stopper in ['release','stop','expire','change','spp','lost','hold','normal']:
        a=Desk();a.midi(0,0xfa)
        for i in range(48):a.midi(i*1000,248)
        a.hold=stopper=='hold';a.touch(47100,40,80)
        assert not a.events
        if stopper in ('release','hold'):a.touch(47200,40,80,False)
        if stopper=='stop':a.midi(47300,252)
        if stopper=='change':a.select(69)
        if stopper=='spp':a.midi(47300,242,1)
        if stopper=='expire':a.expire(90000)
        else:a.midi(49000 if stopper=='lost' else 48000,248)
        assert bool(a.events)==(stopper in ('hold','normal')),stopper
    a=Desk();a.change('In');a.midi(0,242,1);a.midi(0,251)
    for i in range(42):a.midi(i*1000,248)
    a.touch(41500,0,0);a.midi(42000,248)
    assert a.events[0][0]==42000
    a=Desk();a.change('Out');a.emit_until(0);a.touch(6000,21,37);a.set_tempo(100)
    a.emit_until(24000);assert a.events==[(24000,'on',(21,37))] and a.tempo==100
    print('PASS panel gestures, modes, clock in/out (six tempos x 60 seconds), SPP, stop, dropout, hold')
    f=d.Fixture(SIM)
    for p in range(66,87):
        a=Desk();a.select(p);a.midi(0,250)
        for i in range(48):a.midi(i*1000,248)
        a.touch(46020+1000,51,82);a.touch(47998,53,82)
        assert not a.events
        a.midi(48000,248);a.touch(48150,62,80);a.touch(49000,62,80,False)
        assert [e[:2] for e in a.events]==[(48000,'on'),(48150,'move'),(49000,'off')]
        events=[(51,82,False)]+[(*xy,kind!='off') for _,kind,xy in a.events]
        assert observe(f,p,events)==[(0,15),(2147418112,240),(2147418112,240),(0,15)]
        assert observe(f,p,events,hold=True)[-1]==(2147418112,240)
    print('PASS 21 factory Looper preset controls + Hold; timing from host model, not render timing')
if __name__=='__main__':check()
