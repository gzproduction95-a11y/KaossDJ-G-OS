from revision import *
candidate.build6=build6
from test_snap import expected
"""Recreate the pre-FX project kick + off-beat cymbal fixture at SSI block rate."""
from test_meter_32 import *
from math import fmod
def drum(bpm,n):
    t=n/12000
    z=fmod(t,60/bpm)
    r=(n*4*2654435761+2**31)%2**32-2**31
    k=sin(6.283185*(55*z+2*(1-exp(-60*z))))*.62*exp(-z*26)
    return round(32000*(k+.15*exp(-fmod(t,30/bpm)*135)*r/2147483648))
def challenge():
 d=Desk()
 c=d.c
 c.hook_del(d.stack)
 for a,b in [(90,115),(128,140)]:
    data=b''.join(pack('<4i',x<<16,-x<<16,y<<16,-y<<16) for x,y in ((drum(a,n),drum(b,n)) for n in range(72000)))
    for k,bpm in ((m.A,a),(m.B,b)):
        d.keys(TAP);d.keys(TAP|k);d.service(200)
        runbuf(c,data,False)
        v=m.word(c,ADDR+32)
        d.keys(TAP);d.service(24200);d.keys(0);d.service(24250)
        print('drum',bpm,'observed',v/100,'applied',d.bpm()/100)
        assert abs(v-bpm*100)<=100 and d.bpm()==expected(v)
 print('PASS four kick and cymbal combinations')
def switches():
    for mask in range(4):
        sent=transmit(-1,mask)
        base=buses(render(sent,raw=m.target))
        other=buses(render(sent,raw=m.target,delta=200000))
        assert (base[0]!=other[0])==bool(not mask&1)
        assert base[3]==other[3]
        blank=[tuple([a,b,c,d]) for a,b,c,d in sent]
        if not mask&2:
            blank=[(a,b,c&65535,d&65535) for a,b,c,d in sent]
            silent=buses(render(blank,raw=m.target))
            assert silent[0]!=base[0] and silent[3]==base[3]
        print('PASS six, RCA change and headphone independence',mask)
if __name__=='__main__':
 init();challenge();switches()
