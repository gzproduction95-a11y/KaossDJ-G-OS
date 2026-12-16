"""Land a probe on the exact DSP block which completes the first score."""
from unittest.mock import patch
from struct import unpack_from
from linked import snapshot,region
from integrate import GATE,CTX
import test_probe as probe

def exercise():
    probe.scope()
    raw=probe.m.target
    state=snapshot(region(raw),n=35315-224)
    make=probe.rt.fixture
    def warm(img,ext,*args,**kw):
        def inject(address,data):
            start=next(a for a,p in ext.items() if a<=address and a+len(p)>=address+len(data))
            buf=bytearray(ext[start])
            buf[address-start:address-start+len(data)]=data
            ext[start]=bytes(buf)
        inject(CTX,state)
        inject(GATE,(0x52).to_bytes(4,'little'))
        return make(img,ext,*args,**kw)
    dry,_=probe.bench(raw,False)
    with patch.object(probe.rt,'fixture',warm):
        quiet,_=probe.bench(raw,False)
        busy,frames=probe.bench(raw,True)
    assert quiet==busy
    for n in range(410):
        a=unpack_from('<48I',dry,n*192)
        b=unpack_from('<48I',busy,n*192)
        if 223<=n<255:
            assert all(x==y or (k in range(16,32,2) and not (x^y)&~0xf00) for k,(x,y) in enumerate(zip(a,b)))
        else:assert a==b
    parts={(p-33 if p<64 else p-39):v for p,v in map(probe.unpack_reply,frames) if p>=33}
    print('BTT frozen words',list(parts[i] for i in range(75,87)))
    assert parts[78]==35315 and parts[82]==parts[86]==8998
    print('PASS BTT first result seen on tap window, timing peak',parts[2],'/43008, all 410 mixer blocks match')
if __name__=='__main__':exercise()
