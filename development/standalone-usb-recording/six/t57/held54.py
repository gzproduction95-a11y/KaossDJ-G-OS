from build54 import candidate,isolated,T51
from dataclasses import replace
from tempo.verify_tempo import *
from t5.storage.regression import inherited
from t5.panel.check_panel import PanelDesk,m,TAP
from t52.blink.verify import verify_assignments,ordinary_display,leds
def timing(v):
    e=Em(v)
    for raw in range(4000,30001):
        e.commit(raw);x=expected(raw);p=period(x)
        assert e.c.mem_read(BPM,2)==pack('<H',x) and e.wire==[bytes((0xb6,0x12,x>>8,0x32,(x>>1)&127))],(raw,e.wire)
        assert e.fields()==(1,0,p//4,p-1,p//4+1),(raw,e.fields())
        assert e.leds()==(e.pattern(x),)*5
    print('PASS 26001 tempos, rounding, native UART, screen and beat period')
    for val in (4000,6501,8998,9935,9999,11999,12350,13997,15000,19999,20500,30000):
        e.commit(val); x=expected(val);p=period(x)
        for tick in range(p*5):
            e.tick()
            want=(0,)*5 if tick%p<p//4 else (e.pattern(x),)*5
            assert e.leds()==want and not e.restored,(val,tick,p,e.fields())
    print('PASS 12 pulse trains through 5 beats; no expiry until release')
    for bpm in (9000,12350,14950):
        e.c.mem_write(BPM,pack('<H',bpm))
        e.call(0xa440);assert e.fields()==(1,5000,-1,0,1)
        for _ in range(3800):e.tick()
        assert e.fields()==(1,1200,80,200,200),e.fields()
        for _ in range(1200):e.tick()
    assert e.restored==3
    print('PASS manual BPM and native timeout')
    e.c.mem_write(RAW,bytes([1]))
    e.call(0xa440)
    still=e.leds()
    for _ in range(4100):
        e.tick()
        assert e.leds()==still and any(still)
    assert e.fields()==(1,900,-1,0,0),e.fields()
    print('PASS no manual timeout flash while waiting for automatic reading')
def combo(c):
    with inherited(c):
        for count in (4,6):
            for i,(raw,external,valid) in enumerate([(8998,0,True),(13997,0,True),(12350,0,True),(9999,0,True),(0,0,False),(10701,1,False),(9200,2,False)]):
                d=PanelDesk(count); key=m.A if i in [0,3,4,5] else m.B
                t=5000; d.program(34); d.run(0x601c); idle=leds(d)
                if external==1:d.mode(1)
                d.time(t); d.keys(TAP);d.keys(TAP|key); d.service(t+40)
                def at(a,n):return bytes(d.c.mem_read(a,n))
                assert at(RAW,1)==bytes([1 if key==m.A else 2])
                before=d.bpm()
                if external==2:d.c.mem_write(RAW-144-8,pack('<H',12))
                def inject(k,q):d.c.mem_write(RAW+k,pack('<I',q))
                inject(32,11903 if raw else 0);inject(4,36000)
                d.service(t+12000); assert d.bpm()==before
                inject(32,raw);inject(4,47359);d.service(t+15786)
                assert d.bpm()==before and at(RAW+1,1)==bytes(1)
                d.clear();inject(4,47360); d.service(t+15787)
                x=expected(raw) if valid else before
                print('held',count,raw,'tempo',d.bpm(),'display',at(STATE,8).hex(),'wire',d.wire.hex(),'accepted',at(RAW+1,1).hex())
                assert d.bpm()==x and at(RAW+1,1)!=bytes(1),(raw,x,d.bpm())
                if valid:
                    assert at(STATE,8)==bytes([1])+bytes(7),at(STATE,8)
                    lights=leds(d);assert lights!=idle
                    d.run(0xa818); assert leds(d)==(bytes(3),)*5
                    assert bytes((0xb6,0x12,x>>8,0x32,(x>>1)&127)) in d.wire
                else:assert b'\xb6\x12' not in d.wire
                inject(32,15000);d.clear()
                for delay in [15800,16200,16800]:d.service(t+delay)
                assert d.bpm()==x and b'\xb6\x12' not in d.wire
                d.keys(TAP if i%2 else key);d.service(t+17000)
                assert at(RAW,1)==bytes(1) and b'\xb6\x78\x56' in d.wire
                assert leds(d)==idle,(i,'first up',at(STATE,24),leds(d),idle)
                d.keys(0);d.service(t+17200);d.run(0xa818)
                assert d.bpm()==x and leds(d)==idle,(i,'both up',at(STATE,24),leds(d),idle)
                d.finish()
            print('PASS both release orders, both decks, no stale apply, no MIDI overwrite, restored at release',count)
def assign(c):
    from t5.panel import check_panel
    from unittest.mock import patch
    original=check_panel.mask
    with patch.object(check_panel,'mask',lambda keys,k:original(keys,'Mode' if k=='Shift' else k)):
        verify_assignments(c)
    old=replace(c,vsb=next(T51.glob('*.vsb')).read_bytes(),dsp=next(T51.glob('*.bin')).read_bytes())
    for controller in (False,True):assert ordinary_display(old,controller)==ordinary_display(c,controller)
    print('PASS T5.1 ordinary preset/Controller parity')
if __name__=='__main__':
    with isolated():
        b,c=candidate()
        print('held',c.hashes)
        if 'combo' in sys.argv:combo(c)
        if 'timing' in sys.argv:timing(c.vsb)
        if 'assign' in sys.argv:assign(c)
