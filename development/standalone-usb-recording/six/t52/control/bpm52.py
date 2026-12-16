"""Run the inherited PCM/SSI/USB tests, adding main-loop service while held.
Do not alter the expected BPM or the original post-release checks."""
import sys,inspect
from importlib import import_module
from pathlib import Path
from unittest.mock import patch
from t5.storage import regression

def event(fn,anchor,line):
    code=inspect.getsource(fn)
    assert code.count(anchor)==1
    env=fn.__globals__.copy()
    exec(compile(code.replace(anchor,line+anchor),'<T52 '+fn.__name__+'>','exec'),env)
    return env[fn.__name__]

def btt(candidate):
    import check_dsp_master_runtime as dsp
    root=Path(__file__).resolve().parents[2]
    paths=[str(root/'t4'/'btt'),str(root/'t33')]
    with patch.object(sys,'path',[*paths,*sys.path]),patch.object(dsp,'INPUT',0x520000),patch.dict(sys.modules,integrate=import_module('t4.btt.integrate')):
        for name in ('test_btt','linked','panel'):
            sys.modules[name]=import_module('t4.btt.'+name)
        test=import_module('t4.btt.regression')
        test.start(lambda:candidate.runtime_pair)
        pcm=test.region(candidate.dsp)
        rows=test.verify(candidate.dsp)
        relay=event(test.relay,"    m.buttons(s,TAP);p.service(", """    runbuf(c,bytes(16*(47360-m.word(c,ADDR+4))),False)
    p.service(m.entries['duplex_service']&~1)
    assert int.from_bytes(m.read(c,0x20000e94,2),'little')==9000
    print('PASS 90.00 BPM latched BEFORE release, draft survives empty second window')
""")
        relay(rows)
        test.quantize()
        held=event(test.test,"        value=release(d,t,k,b,lock)", """        if m.word(d.c,ADDR+4)<47360:
            feed(d,bytes(47360-m.word(d.c,ADDR+4)))
        d.service(t+16000)
        assert d.bpm()==(before if lock or not b else expected(b)),(before,a,b,d.bpm())
""")
        held(pcm)
        test.standalone(pcm)

def snap(previous,c):
    # Add only the elapsed callback counter and held service to T3.3 gestures.
    sys.modules['revision']=previous
    src=previous.HERE.parent/'t33/test_snap.py'
    d={'__name__':'snap52','__file__':str(src)}
    exec(compile(src.read_text(),str(src),'exec'),d)
    d['init']()
    assert d['m'].vsb==c.vsb and d['m'].target==c.dsp
    src2=inspect.getsource(d['panel'])
    for marker,add in [
        ('            d.keys(TAP if i%2',"""            d.c.mem_write(ADDR+4,pack('<I',47360))
            d.service(1000*i+550)
            assert d.bpm()==expected(raw)
"""),
        ('    d.keys(0);d.service(4100)',"""    d.c.mem_write(ADDR+4,pack('<I',47360))
    d.service(4090)
    assert d.bpm()==12000
""")]:
        assert src2.count(marker)==1
        src2=src2.replace(marker,add+marker)
    exec(compile(src2,'<T5.2 snap>','exec'),d)
    d['panel']()
    d['all_values']()
