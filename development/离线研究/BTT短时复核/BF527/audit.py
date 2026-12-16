"""Validate regression artifacts and target allocation assertions locally."""
from pathlib import Path
from hashlib import sha256
import csv
from stream import source,init
from verify import asm,pcm
def lines(file):return Path(file+'.log').read_text().splitlines()
assert len(asm(source()))==1248
assert len(init(0x40000))==10112
assert sha256(pcm.read_bytes()).hexdigest()==Path('../同源比较/pcm.sha256').read_text().strip()
for group in ('flux','extremes'):
 assert len(lines(group))==8 and all('exact' in x for x in lines(group))
assert len(lines('perf'))==5
assert all(int(x.split()[1])<=2200 and int(x.split()[3])<36000 and int(x.split()[4])<48000 for x in lines('perf')[1:])
assert 'PASS 1878 score calls bit-exact' in lines('score')
for group,n in [('route',16),('pool',3),('panel',5),('stream',13)]:
 assert sum('PASS' in x for x in lines(group))==n
for file,n in [('results.csv',313),('holdout.csv',120)]:
 assert Path(file).read_bytes()==(Path('reference')/file).read_bytes()
 assert len(list(csv.DictReader(open(file))))==n
print('PASS offline artifact checks. No device access.')
