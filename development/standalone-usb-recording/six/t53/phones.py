"""Compare actual 1.06 and T5.2 DSP controls with both CUE switches OFF."""
from delay import measure as m
from unittest.mock import patch
import hashlib
def run(raw,deck,transport,balance,cue):
    native=m.CALL
    def control(addr,*args):
        if addr==0xe9e022:args=(balance,)
        return native(addr,*args)
    with patch.object(m,'CALL',control):
        def diff(tag):return m.simulate(raw,deck,transport,'idle52','cue' if cue else 'off',tag=tag)
        wet=diff(True);ref=diff(False)
    def delta(name):return [tuple(x-y for x,y in zip(a,b)) for a,b in zip(wet[name],ref[name])]
    main=delta('main');hp=delta('phones')
    peak=max(abs(x) for pair in hp for x in pair)
    assert peak>0 if (balance or cue) else peak==0,peak
    if peak:
        result=m.compare(main,hp)
        assert all(r['offset_from_main']==0 and abs(r['correlation'])>.999 for r in result)
    print(deck,transport,balance,cue,peak,[(r['offset_from_main'],r['correlation']) for r in result] if peak else 'silent',flush=True)
    return main,hp
raw=m.raw_for(m.ROOT/'固件交付/DualDeck-T5.2/DualDeck_T52_DSP.bin')
assert hashlib.sha256(raw).hexdigest()=='3be70d00e3fa8bfbf9578ab9fc57d2f4e2d2c544b38405cbb91a0efb49c2f666'
base={}
for ver,image in [('1.06',m.raw_for('1.06')),('T5.2',raw)]:
    print(ver,hashlib.sha256(image).hexdigest())
    for tr in (('rca',) if ver=='1.06' else ('rca','usb4','rca_rec')):
        for deck in 'AB':
            for bal,cue in [(0,False),(64,False),(127,False),(0,True)]:
                out=run(image,deck,tr,bal,cue)
                if tr=='rca':
                    if ver=='1.06':base[deck,bal,cue]=out
                    else:assert out==base[deck,bal,cue]
print('PASS both cues off, center vs endpoints, 1.06 and T52 identical under RCA; USB4 and recording tests')
