"""Cold simulated panel, no earlier pad press. Check central 42 as negative control."""
from waits import (base, fixture, select_image, prepare, HANDLER, WAIT, LOG, C, engine, select,
                   play, send, pump, start, stop, execute, STATE, MASK, unpack_from)
def trial(old,central):
    im,put,code=prepare()
    jump,im[HANDLER]=fixture(12)
    put(WAIT,jump)
    im[LOG]=bytes(16)
    def bind(n): return engine.bind_factory(engine.preset(n))
    def snap():return C.readout(((STATE,40),(MASK,4)))
    def pad(value):return send(0x5c,value)+pump()
    code+=select(1)+pump()+bind(1)+play(128)+snap()
    if central:
        code+=select(42)+pump()+bind(42)+play(128)+pad(127)+play(128)+snap()
        code+=pad(0)+play(128)+snap()
    else:
        code+=start(2,42)+pump()+bind(42)+play(128)+snap()
        code+=stop(2)+play(128)+snap()
    code+=C.halfwords(0x6000,C.HALT)
    out=execute(im,code,200000000)
    assert out[4]==out[8]==out[14]==0 and out[40:44]==bytes(4)
    if not central and old:
        assert out[44:]==bytes.fromhex('ee03010f8ed5ad'),out[44:].hex()
        print('PASS cold first touch, 2.0.1 right zone 42 stalls in ADD58E')
        return
    assert len(out)==132
    down,up=out[44:88],out[88:132]
    for r in (down,up):
        assert r[14]==r[15]==0 and r[40:44]==bytes(4)
    if central:
        assert down[4]&4 and not up[4]&4 and down[5]==up[5]==41 and down[8]==up[8]==0
        print('PASS cold central 42, press/release', '2.0.1' if old else '2.0.3')
    else:
        assert down[8]==3 and down[12]==41 and up[8]==0 and up[5]==0 and up[37]==1
        print('PASS cold first touch, 2.0.3 right zone 42 and release, selected 01 preserved')
with base.isolated():
    b,c=base.candidate()
    print(c.hashes)
    for old in (True,False):
        select_image(b,c,old)
        for central in (True,False): trial(old,central)
