from pathlib import Path
from build53 import isolated,candidate,T52
import repro,inspect
source=inspect.getsource(repro.run52)
source=source.replace('select(52)','select(1)').replace('engine.preset(52)','engine.preset(1)')
exec(source,repro.__dict__)
with isolated():
    b,c=candidate()
    d=T52.parent/'DualDeck-T5.3'
    assert c.vsb==next(d.glob('*.vsb')).read_bytes() and c.dsp==next(d.glob('*.bin')).read_bytes()
    print('matched release pair',c.hashes)
    for x in (8,32,64):
        repro.run52(c,42,(x,16),64,frames=1024)
