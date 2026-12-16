from nv import *
from dataclasses import replace
def check(c,button):
    data=[]
    with inherited(c):
        for q in [A_KEYS,B_KEYS]:
            for k in (7,0x18,0x17,0x16,0x3e,0x6d):
                d=PanelDesk(4);report(d)
                d.program(35)
                d.clear()
                report(d,mask(q,button) if button else 0)
                if k==7:
                    d.event(8,17);d.event(9,62);d.touch(True);d.event(8,83);d.touch(False)
                else:
                    d.event(k,127);d.event(k,0)
                report(d)
                value=(bytes(d.wire).hex(),d.c.mem_read(0x200028dc,1)[0],d.c.mem_read(0x20000f0b,1)[0])
                print(button,q['Cue'][0],k,value)
                data.append(value)
    return data
with base.isolated():
    _,c=base.candidate()
    print(c.hashes)
    old=replace(c,vsb=V56,dsp=BIN56)
    a=check(old,'Shift')
    b=check(c,'Mode')
    free=check(c,None)
    new=check(c,'Shift')
    assert new==free
    assert a==b
    print('PASS legacy Shift parity for pad, Hold, Tap, value and both headphone buttons; unassigned Shift is inert')
