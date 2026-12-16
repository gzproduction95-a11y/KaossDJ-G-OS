from abtest import go,root,json
from build53 import candidate,isolated
with isolated():
    _,c=candidate()
    print(c.hashes,flush=True)
    go(c,53)
    old,new=[json.loads((root/('level%d.json'%i)).read_text())['results'] for i in (0,53)]
    assert len(old)==len(new)==7
    for x,y in zip(old,new):
        assert x['dry']['hash']==y['dry']['hash']
        assert y['wet']['db'][1][2]==0 and 'guard 0 ' in y['wet']['meta'][1]
        assert max(y['delta'][:2])<=2.0
    print('PASS 7 matched level checks, no guard trip, single waveforms identical')
