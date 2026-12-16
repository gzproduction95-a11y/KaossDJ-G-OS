"""Offline T5.2 pair builder, with T5.1 as the installation source."""
from contextlib import contextmanager
from dataclasses import replace
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from hashlib import sha256
import candidate51
from dspaudit.data51 import cached
from t5.panel.dsp import controller
from t5.storage import pair
from t52.audit.ordered_dma import ordered_dma
from t52 import blink
from t5.engine import fast_graph,isr
import verify,shadow,watch,tempo52,compact52

HOME=Path(__file__).resolve().parents[1]
T51=candidate51.T5.parent/'DualDeck-T5.1'
OLD=next(T51.glob('*.bin')).read_bytes()
assert sha256(OLD).hexdigest()=='e92136e990e5eca6c396df3686d66afc02ad85e96969d4109ccafcdacdad776c'

def controller_source():
    s=(controller.HERE/'controller.S').read_text()
    def edit(a,b):
        nonlocal s
        assert s.count(a)==1,a
        s=s.replace(a,b)
    # An idle primary can service any source. When already used by a
    # borrowed or native/held pad, route a second source to the aux graph.
    edit('''unique_program:
    CC = R4 == 1;
    IF CC JUMP start_primary;
    CC = R1 == 0;
    IF CC JUMP start_shadow;
    R1 = B[P5+NATIVE] (Z);
    CC = BITTST(R1,2);
    IF CC JUMP job_done;
start_primary:''','''unique_program:
    CC = R0 == 0;
    IF !CC JUMP need_secondary;
    R2 = B[P5+NATIVE] (Z);
    CC = BITTST(R2,2);
    IF !CC JUMP start_primary;
need_secondary:
    CC = R1 == 0;
    IF CC JUMP start_shadow;
    JUMP job_done;
start_primary:''')
    # The native loader waits for the audio interrupt to drain its old
    # slot flags at ADEf54. Never stop the original graph for this wait.
    edit('''    R1 = 9 (X);
    R0 = R0 | R1;
    [P0] = R0;''','''    CC = BITTST(R0,1);
    R0 = 0;
    R1 = 3;
    IF CC R0 = R1;
    [P0] = R0;''')
    edit('    R1 = 10 (X);\n    [P1] = R1;', '    R1 = 3;\n    [P1] = R1;')
    # A borrowed central XY on the second graph inherits native depth.
    edit('''shadow_ready:
    R0 = R7 >> 24;''','''shadow_ready:
    CC = R4 == 1;
    IF !CC JUMP shadow_commit;
    R0 = B[P5+NATIVE_DEPTH_KNOWN] (Z);
    CC = R0 == 0;
    IF CC JUMP shadow_commit;
    R0 = B[P5+NATIVE_DEPTH] (Z);
    INVOKE '''+hex(shadow.new(0xade4aa))+'''
shadow_commit:
    R0 = R7 >> 24;''')
    # Do not republish an over-budget graph on later HOLD or C6 events.
    edit('''    B[P5+SHADOW_PROGRAM] = R0;
    B[P5+SHADOW] = R4;''','''    B[P5+SHADOW_PROGRAM] = R0;
    R0 = 0;
    B[P5+38] = R0;
    B[P5+39] = R0;
    B[P5+SHADOW] = R4;''')
    edit('''publish:
    ADDR P0, MODE''','''publish:
    ADDR P0, MODE
    R0 = B[P5+38] (Z);
    CC = R0 == 0;
    IF !CC JUMP no_shadow;''')
    edit('''    R1 = 3;
    [P1] = R1;
    SSYNC;
    INVOKE PRIMARY_LOADER''','''    R1 = B[P5+38] (Z);
    CC = R1 == 0;
    R1 = 0;
    R2 = 3;
    IF CC R1 = R2;
    [P1] = R1;
    SSYNC;
    INVOKE PRIMARY_LOADER''')
    return s

@contextmanager
def isolated():
    src=compact52.compact(blink.panel_source(candidate51.panel_source()))
    with TemporaryDirectory() as tmp:
        p=Path(tmp)
        (p/'controller.S').write_text(controller_source())
        with patch.object(controller,'HERE',p),patch.object(candidate51,'panel_source',lambda:src),candidate51.isolated(),compact52.seeded(),cached(),ordered_dma():
            base=verify.build
            with patch.object(verify,'build',lambda:watch.attach(base())):
                yield
def candidate():
    b,c=candidate51.candidate()
    v=tempo52.patch(blink.patch(c.vsb))
    pair.verify(v,c.dsp,OLD)
    assert pair.sectors(c.dsp,OLD)==pair.sectors(c.dsp)
    return b,replace(c,vsb=v)
if __name__=='__main__':
    with isolated():
        b,c=candidate()
        print('T5.2 TEST',c.hashes)
        print('patches',[(hex(a),len(b)) for a,b in b.patches.items()])
        print('blocks',[(hex(a),len(b) if type(b)!=int else b) for a,b in b.blocks.items()])
