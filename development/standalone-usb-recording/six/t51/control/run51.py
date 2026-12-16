"""Offline-only tests on the integrated in-memory pair."""
import sys
from candidate51 import isolated,candidate
from t5.storage import regression
from raw_panel import run as panels
from tempo.verify_tempo import pulse_train,all_values,panel,T5
def review(b,c,items):
    print('EXPERIMENT',c.hashes)
    regression.verify_fixture(c,b.blocks,b.patches)
    for name in items:
        if name=='raw':
            panels(c,guard=True)
        elif name=='tempo':
            old=T5.read_bytes()
            pulse_train(old,c.vsb)
            all_values(old,c.vsb)
            panel(c.vsb,c.dsp)
        else: regression.run(c,(name,))
if __name__=='__main__':
    with isolated():
        review(*candidate(),sys.argv[1:] or ('raw','tempo','panel'))
