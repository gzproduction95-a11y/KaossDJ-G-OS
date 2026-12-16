"""Verify the recorded timing matrix without running the CPU model again."""
from collections import Counter
from pathlib import Path
import hashlib
import json

here=Path(__file__).resolve().parent
root=here.parents[3]
rows={}
for file in ['measurement.json','armed_rca.json']:
    data=json.loads((here/file).read_text())
    assert data['rate']==48000 and data['injected_a_delay']==28
    for ver,image in data['version'].items():
        path=(root/'incoming/KAOSS-DJ_SPI_000000-0EFFFF_c22015.bin' if ver=='1.06' else
              next((root/'固件交付'/('DualDeck-'+ver)).glob('*.bin')))
        assert hashlib.sha256(path.read_bytes()).hexdigest()==image['dsp_sha256'],ver
        for c in image['cases']:
            k=(ver,c['deck'],c['transport'],c['route'])
            assert k not in rows
            rows[k]=c
expected={(v,d,t,r)
          for v in ('1.06','T4','T5')
          for d in ('A','B')
          for t in ('rca','rca_rec','usb4','usb6') if t=='rca' or v!='1.06'
          for r in ('dry','idle52')}
assert rows.keys()==expected
print('cases by version',dict(Counter(k[0] for k in rows)))
for path in ('cue','master_hp','pre','rec'):
    d=[(k,x) for k,row in rows.items() for x in row['results'].get(path,())]
    assert len(d)==(48 if path=='rec' else 72)
    assert all(x['offset_from_main']==0 and abs(x['correlation'])>.99999 for k,x in d)
    print(path,len(d),'individual channels at 0 sample displacement, minimum |r|',min(abs(x['correlation']) for k,x in d))
for k,r in rows.items():
    reference=rows[('T4',*k[1:])]
    assert reference['pcm_sha256']==r['pcm_sha256'],k
    assert set(r['pcm_sha256'])=={'main','cue','master_hp','pre'}|({'rec'} if k[2]!='rca' else set())
    if k[-1]=='idle52':
        dry=rows[(*k[:3],'dry')]
        assert dry['pcm_sha256']['cue']==r['pcm_sha256']['cue'],k
print('PASS all matching bus hashes across versions in like-for-like cases')

held={}
for file in ('touched.json','cutoffs.json'):
    for ver,image in json.loads((here/file).read_text())['version'].items():
        path=(root/'incoming/KAOSS-DJ_SPI_000000-0EFFFF_c22015.bin' if ver=='1.06' else
              next((root/'固件交付'/('DualDeck-'+ver)).glob('*.bin')))
        assert hashlib.sha256(path.read_bytes()).hexdigest()==image['dsp_sha256']
        for row in image['cases']:
            key=ver,row['deck'],row['transport'],row['route']
            assert key not in held
            held[key]=row
assert len(held)==18
for key,row in held.items():
    assert row['pcm_sha256']==held[('T5',*key[1:])]['pcm_sha256']
    dry=rows[(*key[:3],'dry')]
    assert row['pcm_sha256']['cue']==dry['pcm_sha256']['cue']
    assert row['pcm_sha256']['main']!=dry['pcm_sha256']['main']
    assert all(v['offset_from_main']==0 and abs(v['correlation'])>.99999 for v in row['results']['master_hp'])
    if key[3]=='hold1':
        assert all(-46<=v['offset_from_main']<=-36 and abs(v['correlation'])>.7 for v in row['results']['cue'])
    elif key[3]=='hold1,110,64':
        assert all(v['offset_from_main']==-4 for v in row['results']['cue'])
    else:
        assert key[3]=='hold1,25,64'
        assert all(abs(v['correlation'])<.55 for v in row['results']['cue'])
print('PASS 18 active LPF cases. Cue identical to dry, monitor Master aligned with the changed main bus. Filtered waveforms depend on X.')
