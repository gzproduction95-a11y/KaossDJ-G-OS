"""Run inherited destructive fault models on a sector needing an actual erase.
T5.4 restores 0x4000 to factory. Slot 0 on factory NOR is now a no-op."""
from t5.storage import regression as reg
from contextlib import contextmanager
from unittest.mock import patch
from inspect import getsource
def adapt(f,a,b):
    src=getsource(f)
    for x,y in zip(a,b):
        assert src.count(x)==1
        src=src.replace(x,y)
    ns={}
    exec(src,f.__globals__,ns)
    return ns[f.__name__]
@contextmanager
def tests(c):
    p=reg.qualify.replay
    a=reg.pair.sectors(c.dsp)
    diff=reg.pair.service.differences(reg.pair.service.FACTORY,c.dsp)
    assert a[0] not in diff and a[1] in diff
    print('Factory NOR fault injection uses changed sector',hex(a[1]),'slot 1')
    check=adapt(p.checks,['first=rows[0]','provision_sector(control,0,data'],['first=rows[1]','provision_sector(control,1,data'])
    read=adapt(reg.native_read,['pair.sectors(candidate.dsp)[0]','provision_sector(control, 0,'],['pair.sectors(candidate.dsp)[1]','provision_sector(control, 1,'])
    with patch.object(p,'checks',check),patch.object(reg,'native_read',read):yield
