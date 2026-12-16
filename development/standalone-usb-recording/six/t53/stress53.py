"""Continuous generated signal, left/right independence, dynamic and silence."""
import repro
from repro import run52,iter_unpack,stats,pack
from build53 import isolated,candidate
from contextlib import redirect_stdout
from unittest.mock import patch
from math import sin
from io import StringIO
def sample(n,kind):
    for i in range(n):
        v={'quiet':1<<23,'hot':0x7fffff00,'gap':(1<<29 if i%512<160 else 0),'silent':0,'low':1<<25}[kind]
        yield pack('<ii',int(v*sin(i*.066)),int(v*sin(i*.14)))
with isolated():
    _,c=candidate()
    print(c.hashes)
    for kind in ['silent','low','gap','hot','quiet']:
        with patch.object(repro,'make_input',lambda n:b''.join(sample(n,kind))),redirect_stdout(StringIO()) as log:
            a,b=[run52(c,fx,frames=1024) for fx in (0,42)]
        assert a[0]==b[0] and a[2:]==b[2:]
        assert 'guard 0 ' in log.getvalue().splitlines()[5]
        x,y=stats(a[1]),stats(b[1])
        print(kind,x,y,'delta',y[0]-x[0])
        assert not y[2] and y[0]<=x[0]+2 and y[1]<=x[1]+3
    print('PASS 5 inputs, dry before/after identical, peak and RMS bounds')
