"""In-memory test only. Scale stereo only at a transition between two wet graphs."""
from repro import *
from contextlib import contextmanager
from unittest.mock import patch
def modify_dispatch(original,bits):
    def source(*args,**kw):
        s=original(*args,**kw)
        for a,b in ((isr.DATA,isr.SHADOW_DATA),(isr.SHADOW_DATA,isr.DATA)):
            copy=isr.copy_stereo(a+0x918,b+0x908)
            assert s.count(copy)==1
            new=copy.replace('[P1]=R0;',f'R0=R0>>>{bits}; R1=R1>>>{bits}; [P1]=R0;')
            s=s.replace(copy,new)
        return s
    return source
@contextmanager
def variant(bits):
    with isolated(), patch.object(isr,'dispatch_source',modify_dispatch(isr.dispatch_source,bits)):
        b,c=candidate()
        original=next(D.glob('*.vsb')).read_bytes()
        print('paired VSB delta', [hex(i+0x4f00) for i,(a,b) in enumerate(zip(original,c.vsb)) if a!=b][:48])
        assert c.dsp!=next(D.glob('*.bin')).read_bytes()
        print('Interstage probe bits',bits,c.hashes)
        yield c

if __name__=='__main__':
    import sys
    bits=int(sys.argv[1])
    with variant(bits) as c:
        for n in [42,0,75,34,1]:
            run52(c,n,frames=1024)
        for xy,p in [((106,116),64),((0,0),0),((127,127),127)]:run52(c,42,xy,p,frames=1024)
