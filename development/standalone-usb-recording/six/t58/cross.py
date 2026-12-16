"""Exercise both physical side-report decoders, scheduler, assignment and DSP UART."""
from nv import *
from t5.panel.check_panel import start,stop
from t52.blink.verify import leds

def check(n):
    dev=Model(n)
    d=dev.d
    modes=[mask(q,'Mode') for q in (A_KEYS,B_KEYS)]
    keys=[mask(q,k) for q in (A_KEYS,B_KEYS) for k in ('Play','Sync','Cue')]+[mask(q,'Shift') for q in (A_KEYS,B_KEYS)]
    t=100
    for mod in modes:
        for i in range(16):
            fx=21+i+20*modes.index(mod)
            wheel=[0,0]
            key=0
            if i<8:
                wheel[i//4]=((93,102)[i//4]+64*(i%4))%255
            else:key=keys[i-8]
            d.program(fx);d.run(0xa566);d.clear()
            d.time(t);report(d,mod);report(d,mod|key,wheel)
            old=dev.slots()
            d.time(t+2399);dev.tick()
            assert dev.slots()==old and dev.get(0xa02a)==None
            d.time(t+2400);dev.tick()
            expected=old[:i]+bytes([fx])+old[i+1:]
            assert dev.slots()==expected,(i,mod,dev.slots(),expected)
            assert d.c.mem_read(0x200028dc,1)[0]==8+(i//4 if i<8 else (i-8)//3 if i<14 else i-14)
            if i%2:report(d,key,wheel)
            else:report(d,mod)
            report(d)
            assert not d.wire,(i,d.wire.hex())
            assert d.c.mem_read(0x200028dc,1)[0]==0
            report(d,key,wheel);report(d)
            owner=1+i//4 if i<8 else i-5 if i<14 else 0
            assert d.wire==start(owner,fx)+stop(owner),(i,d.wire.hex())
            t+=3200
        print('PASS',n,'modifier',hex(mod),'all 16 slots, 2399 vs 2400, flash, both release orders, trigger and stop')
    dev.tick(32);dev.check(expected)
    before=dev.slots()
    d.program(82);d.time(t)
    report(d,modes[1]); report(d,modes[1]|keys[6]); report(d,keys[6])
    d.time(t+2500);dev.tick();report(d)
    assert dev.slots()==before
    for i in (0,1):
        t+=4000;d.time(t)
        report(d,modes[0]|modes[1]);report(d,modes[0]|modes[1]|keys[6+i])
        report(d,modes[i]|keys[6+i]);d.time(t+2401);dev.tick();report(d)
        assert dev.slots()[14+i]==82
    dev.tick(32)
    assert dev.slots()[-2:]==b'RR'
    Model(n,dev.banks).check(dev.slots())
    print('PASS both held, either released, early cancel, both shifts saved after restart',n)
with base.isolated():
    _,c=base.candidate()
    print(c.hashes)
    with inherited(c):
        for n in (4,6):check(n)
