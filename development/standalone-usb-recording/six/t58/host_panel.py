"""Exercise the bundled kantrol transport against a modeled T5.8 device."""
from nv import *
from runpy import run_path
from contextlib import redirect_stdout
from io import StringIO
from json import loads
import sys

pyz=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(pyz))
Monitor=run_path(str(pyz),run_name='host_test')['Monitor']

def check(n,revision):
    d=Model(n,did=revision)
    bridge=Monitor(d.get,HOME)
    assert bridge.tag==0x58 and bridge.version=='T5.8' and bridge.direct
    with redirect_stdout(StringIO()) as out:
        bridge.command(dict(op='set',slot=14,fx=17))
        bridge.tick()
    assigned,panel=[loads(row) for row in out.getvalue().splitlines()]
    assert assigned['slots'][14]==17 and panel['slots'][14]==17
    assert len(panel['slots'])==16
    assert panel['device_id']==hex(revision)
    assert panel['storage']==('saving' if revision==0x18050102 else 'unsupported')
    d.tick(35)
    assert bridge.storage(d.get(19))['storage']==('saved' if revision==0x18050102 else 'unsupported')
    if revision==0x18050101:assert not d.writes
    report(d.d,mask(A_KEYS,'Shift'))
    with redirect_stdout(StringIO()) as out:
        bridge.next_poll=0
        bridge.tick()
    notice=loads(out.getvalue())
    assert notice['owner']=='左 Shift' and not notice['assign_idle']
    print('PASS kantrol applies T5.8 slots and reports owner and correct persistence',n,hex(revision))

with base.isolated():
    _,c=base.candidate()
    print(c.hashes)
    with inherited(c):
        for n in (4,6):
            for revision in (0x18050101,0x18050102):
                check(n,revision)
