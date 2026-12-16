"""Review saved artifacts, not a simulator run."""
from pathlib import Path
import hashlib,re
if not __debug__:raise SystemExit('Assertions required')
root=Path(__file__).resolve().parents[2]/'固件交付/DualDeck-T3.3'
for ext,h in [('vsb','ee4467a9713c12d35621b1da618ed690c697cc9ef1f99cf61cf2acb9b8698985'),('bin','8cd0cfe9de07b1262823da3c4e2480e7570882d6669bff8b020564626548a00b')]:
 assert hashlib.sha256(next(root.glob('*.'+ext)).read_bytes()).hexdigest()==h
def log(name):return Path(name+'.log').read_text()
for name,n,passes in [('combined',8,4),('stress',5,4),('audio',8,2)]:
 s=log(name)
 rows=[line for line in s.splitlines() if 'active peak' in line]
 assert len(rows)==n and s.count('PASS')==passes
 assert all('over 0 ' in line for line in rows)
 peak=max(int(re.search(r'Master \d+ peak (\d+)',line)[1]) for line in rows)
 assert peak<43008
 print(name,n,'peak',peak,'margin',43008-peak)
assert log('combined').count('both FX stages match factory references')==4
assert log('combined').count('bpm100 8998')==4
assert 'total 8992 largest 4308 potential payloads after 16-byte header 8904' in log('storage')
print('PASS archived evidence, T3.3 checksums')
