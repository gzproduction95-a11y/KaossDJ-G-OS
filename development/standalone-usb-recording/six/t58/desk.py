from build54 import candidate,isolated
from raw_panel import *
from t52.blink.verify import leds
from check_beat import Desk
from struct import pack
P=0x200049bc
def trial(c,count):
    d=PanelDesk(count)
    report(d)
    glyph={}
    for n in range(1,87):
        d.program(n);d.run(0xa566);glyph[n]=leds(d)
    d.program(1);d.run(0xa566)
    def confirm(s,n):
        a=bytes(d.c.mem_read(P,52))
        assert (a[0],a[1],leds(d))==(s,n if s>=2 else 0,glyph[n]),(s,n,a.hex(),leds(d),glyph[n],d.wire[-27:].hex())
        assert d.c.mem_read(0x20000e71,1)==bytes(1)
    confirm(0,1)

    d.event(8,64);d.event(9,64);d.touch(True)
    confirm(1,1)
    for _ in range(50):
        d.clear();report(d,wheels=(0,166))
        confirm(3,42);assert d.wire==start(2,42),d.wire.hex()
        report(d,wheels=(94,166));confirm(2,52)
        report(d,wheels=(94,0));confirm(2,52)
        report(d);confirm(1,1)
        assert d.wire==start(2,42)+start(1,52)+stop(1),d.wire.hex()
    d.touch(False);confirm(0,1)
    print('PASS 50 held native -> right -> left -> native',count,d.finish())
    def get(k):return d.p.transfer(m.request(0xc0,0xe7,k,0x3400,40))
    shifts=mask(A_KEYS,'Shift')|mask(B_KEYS,'Shift')
    print('ready',get(0))
    assert all(len(get(k))==40 for k in range(2,35))
    assert get(19)==bytes(d.c.mem_read(P,40))
    assert get(36)==get(0x882a)==None
    for q in (A_KEYS,B_KEYS):
        for name in ['Play','Sync','Cue','Shift']:
            d.clear();report(d,mask(q,name));report(d);confirm(0,1);assert not d.wire
    report(d,shifts)
    for val in (0x8000,0x8e05,0x8057,0xffff):assert get(val)==None
    for k in range(16):
        assert get(0xa000+k*256+k+10)[k+4]==k+10
    report(d)
    print('PASS live pages and physical controls',count)
    def action(k):return mask((A_KEYS,B_KEYS)[k-6],'Shift') if k>=6 else mask((A_KEYS,B_KEYS)[k//3],['Play','Sync','Cue'][k%3])
    for k in range(8):
        d.clear();report(d,action(k));confirm(4+k,18+k)
        d.touch(True);d.event(8,23);d.event(9,34);confirm(4+k,18+k)
        assert position(3+k if k<6 else 0,23,34) in d.wire,d.wire.hex()
        d.touch(False);confirm(4+k,18+k)
        report(d);confirm(0,1)
    d.clear()
    for i in range(50):
        report(d,action(6));confirm(10,24)
        report(d,action(6)|action(7));confirm(11,25)
        report(d,action(6));confirm(10,24)
        report(d);confirm(0,1)
        assert d.wire==start(0,24)+start(0,25)+start(0,24)+stop(0),d.wire.hex()
        d.clear()
    print('PASS both Shift slots, last down and release fallback x50',count)
    for i in range(50):
        report(d,wheels=(94,0));confirm(2,10)
        d.touch(True);confirm(1,1)
        report(d,action(0),wheels=(94,0));confirm(4,18)
        report(d,action(0)|action(5),wheels=(94,0));confirm(9,23)
        report(d,action(0),wheels=(94,0));confirm(4,18)
        d.touch(False);confirm(4,18)
        report(d,wheels=(94,0));confirm(2,10)
        report(d);confirm(0,1)
    print('PASS key pad jog latest and fallback x50',count,d.finish())
with isolated():
 b,c=candidate()
 print(c.hashes)
 with inherited(c):
    for count in (4,6):trial(c,count)
