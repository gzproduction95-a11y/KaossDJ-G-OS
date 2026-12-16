import json,glob,hashlib,statistics,struct
from pathlib import Path
D=Path(__file__).resolve().parents[4]/'固件交付/DualDeck-T5.3'
for ext,h in [('vsb','6b2313fec7608266948771acf1aa2fbbf0233a91753dab9361d5c81e72a10c27'),('bin','f44c7f17ae0865ea9b29c76d415f6f51981c430fee3156783a0ac839ea9bc45c')]:
 assert hashlib.sha256(next(D.glob('*.'+ext)).read_bytes()).hexdigest()==h
def snap(f):
 d=json.load(open(f))
 a,b=d['mcu'],d['mcu_end']
 w=d['dsp']['raw_words']
 assert len(w)==89 and w[0]==a['session']==b['session'] and a['phase']==b['phase']==3
 assert w[68]==w[70]==0 and w[71]>>16 in (0,0x5232)
 assert w[71] or w[72:75]==[0,0,0]
 print(f,'generation',w[1],'session',w[0],'program',a['program'],'snapshot peak',w[2],'marker',hex(w[71]),'peak trips last',w[72:75])
 return w
before=snap('test1-probe.json')
start=[snap(f) for f in sorted(glob.glob('clean/*/*.json'))]
assert len(start)==4 and len(set(w[0] for w in start))==1
assert [w[1] for w in start]==[1,2,3,4]
assert all(w[71:75]==[0]*4 for w in start[:3])
assert start[-1][71:75]==[0x52320300,56059,1,56059]
r=snap(glob.glob("repeat3/*.json")[0])
assert r[1]==5 and r[71:75]==[0x52320300,56059,4,52315]
assert r[73]-start[-1][73]==3
for c in (41472,43008,56059,52315,95202,102401):
 print('timing',c,'us',round(c/516.096,2),'vs nominal deadline',round(c/43008*100,1),'%')
rows=[tuple(map(float,l.split())) for l in open('clean.txt')]
for a,b in [(5,90),(96,103),(105,114)]:
 print('median left dBFS',a,b,statistics.median(r[1] for r in rows if a<=r[0]<b))
