from nv import *
from runpy import run_path
from contextlib import redirect_stdout
from io import StringIO
import sys
from json import loads
pyz=HOME.parents[2]/'modern-updater/studio-tests/product22/KAOSS DJ 刷机工具.app/Contents/Resources/Monitor.pyz'
sys.path.insert(0,str(pyz))
Monitor=run_path(str(pyz),run_name='studio')['Monitor']
def exercise(n):
    d=Model(n)
    gui=Monitor(d.get,HOME)
    assert gui.storage(d.get(19))['storage']=='ready'
    with redirect_stdout(StringIO()) as out:
        gui.command(dict(op='set',slot=0,fx=45))
    assert loads(out.getvalue())['storage']=='saving'
    assert gui.storage(d.get(19))['storage']=='saving'
    d.tick(35)
    assert gui.storage(d.get(19))['storage']=='saved'
    expected=d.slots()
    d=Model(n,d.banks,host=False)
    assert d.slots()==expected and expected[0]==45 and d.state()==1
    d.d.time(80);d.d.program(51)
    report(d.d,mask(A_KEYS,'Shift'))
    report(d.d,mask(A_KEYS,'Play')|mask(A_KEYS,'Shift'))
    d.d.time(2580);d.tick(1);report(d.d)
    d.tick(30)
    assert d.slots()[8]==51 and d.state()==1
    d=Model(n,d.banks)
    assert d.slots()[8]==51 and d.slots()[0]==45 and d.state()==1
    for opts,key in ((dict(did=0x18050101),'unsupported'),(dict(used=1),'occupied'),(dict(retry=4),'error')):
        other=Model(n,**opts)
        bridge=Monitor(other.get,HOME)
        assert bridge.storage(other.get(19))['storage']==key
    print('PASS shipped Mac Apply -> EEPROM -> power only -> Shift Play -> USB restart, status/guard',n)
with base.isolated():
    b,c=base.candidate()
    print(c.hashes)
    with inherited(c):
        for n in (4,6):exercise(n)
