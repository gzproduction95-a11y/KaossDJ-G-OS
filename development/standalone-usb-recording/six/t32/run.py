"""Reuse T3's tests with the current revision, keeping every T3 log intact."""
from revision import *
import os,runpy
import release
assert release.HERE==HERE32
candidate.build6=build6
def run_test(name,*args):
    sys.argv=[str(D/(name+'.py')),*args]
    runpy.run_path(sys.argv[0],run_name='__main__')
name=sys.argv[1]
if name in ['mcu','beat','chain','stress','replay']:
    run_test('regress',name)
elif name=='install':
    import upgrade
    v,b,_,ipl,_=build6()
    print(sha256(v).hexdigest(),sha256(b).hexdigest())
    for folder in (T3,T3.parent/'DualDeck-T3.1'):
        old=next(folder.glob('*.vsb')).read_bytes()
        assert next(folder.glob('*.bin')).read_bytes()==b
        for source,target in ((old,v),(v,old)):
            def packets(data):
                return [(a,data[256+a-upgrade.START:256+a-upgrade.START+upgrade.PACKET]) for a in range(upgrade.START,upgrade.END,upgrade.PACKET)]
            status,result,trace=upgrade.replay(ipl,source[256:],packets(target))
            assert status=='complete' and result==target[256:]
            assert upgrade.boot_choice(ipl,result)=='application'
            assert {a for op,a,_ in trace if op=='erase'}=={0x5000,0xdc00,0xf800}
        print('PASS',folder.name.split('-')[-1],'to T3.2 and reverse, three pages, identical DSP')
    upgrade.test(v,b,ipl)
elif name=='six':run_test('test_six')
elif name=='final':run_test('final_check')
elif name in ('extra','reopen','relay'):run_test(name)
else:raise ValueError(name)
