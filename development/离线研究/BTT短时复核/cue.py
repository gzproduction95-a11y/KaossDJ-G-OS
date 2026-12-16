"""Run from six/t33 with t33 and the six test harness on PYTHONPATH."""
from render import frames,carrier,render,buses
from pathlib import Path
from hashlib import sha256
from functools import lru_cache
root=Path(__file__).resolve().parents[2]
image=(root/'固件交付/DualDeck-T3.3/DualDeck_T3_3_DSP.bin').read_bytes()
assert sha256(image).hexdigest()=='8cd0cfe9de07b1262823da3c4e2480e7570882d6669bff8b020564626548a00b'
@lru_cache(None)
def listen(cues,muted=-1):
 data=[carrier(i%4,f,3) for i,f in enumerate(frames(muted))]
 return buses(render(data,raw=image,cues=cues))
all_on=listen(3)
for label,cues,mute in [('A',2,-1),('B',1,-1),('USB5',3,4),('USB6',3,5)]:
 other=listen(cues,mute)
 assert other[3]!=all_on[3]
 assert other[:3]==all_on[:3]
 print('PASS removing',label,'from A+B+5+6 changes headphones only')
