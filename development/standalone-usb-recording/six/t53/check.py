"""Cross-check the paired runs. No device I/O or binary output."""
import hashlib, json
from pathlib import Path
p=Path(__file__).resolve().parent
folder=p.parents[2]/'固件交付/DualDeck-T5.2'
versions=[json.loads((p/f'level{n}.json').read_text()) for n in (0,2)]
v0,v1=versions
assert v0['hashes'][:2]==[hashlib.sha256(next(folder.glob(ext)).read_bytes()).hexdigest() for ext in ('*.vsb','*.bin')]
assert len(v0['results'])==len(v1['results'])==7
for a,b in zip(v0['results'],v1['results']):
    assert a['dry']==b['dry']
    sa,sb=a['wet'],b['wet']
    assert all(sa[k]==sb[k] for k in ('xy','pitch','depth','n'))
    assert [i for i in range(4) if sa['hash'][i]!=sb['hash'][i]]==[1]
    assert all('guard 0 ' in row['wet']['meta'][1] for row in (a,b))
    if sa['n']==42:
        assert a['delta'][0]>12 and abs(b['delta'][0])<1.6 and abs(b['delta'][1])<1
    print(sa['n'],sa['xy'],sa['pitch'],sa['depth'],a['delta'][:2],b['delta'][:2])
for name,marker in [('phones','PASS both cues off'),('press','PASS press and release, then Master zero/full 4'),('pressure','PASS only deliberate')]:
    assert marker in (p/f'{name}.log').read_text()
print('PASS T5.2 hashes, 7 level comparisons, unchanged audio without second FX, phones and controls')
