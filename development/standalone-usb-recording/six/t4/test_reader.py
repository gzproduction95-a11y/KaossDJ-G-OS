"""Fixed-page API / Mac reader. Negative and complete host flows. No hardware."""
from t4_reader import *
from struct import pack
from functools import reduce
from operator import xor
from unittest import TestCase
from unittest.mock import patch
import t4_reader as reader
from integrated import build6
def packet(i,n):
    phase=i+(33 if i<31 else 39)
    digits=tuple(n>>(j*7)&127 for j in range(5))
    return pack('<4I',42,3,0,0)+b'\xb6\x72M'+b''.join(bytes([182,115,d]) for d in digits)+bytes([182,116,reduce(xor,digits,phase),182,117,phase])
def test():
    build6()
    words=[42,7,39958]+[k*0x10000 for k in range(3,89)]
    words[35:43]=words[19:27]
    words[68]=1; words[70]=0
    words[76]=584;words[78]=35315;words[81]=0;words[82]=8998
    raw=[packet(i,n) for i,n in enumerate(words)]
    broken=bytearray(raw[4]);broken[36]^=1
    tc=TestCase()
    tc.assertRaises(RuntimeError,collect,raw[1:])
    tc.assertRaises(RuntimeError,collect,raw[:4]+[broken]+raw[5:])
    tc.assertRaises(RuntimeError,collect,raw[:5]+[packet(4,13)]+raw[5:])
    tc.assertRaises(RuntimeError,collect,raw[:5]+[pack('<I',43)+raw[5][4:]]+raw[6:])
    assert collect(raw[:4]+[broken]+raw[5:]+raw[:5])==words
    def run(active):
        requested=[]
        seq=iter(raw)
        def get(k):
            requested.append(k)
            if k==0:return SIGNATURE+pack('<18H',*PAGES[1:])
            if k==2 and active and 1 in requested:return next(seq,raw[0])
            if k in [1,2] and active:return raw[0]
            return bytes(40)
        with patch.object(reader,'sleep',lambda _:None):data=one(get)
        assert requested.count(1)==int(active)
        assert 'dsp' in data if active else 'note' in data
        return data
    assert 'dsp' not in run(False)
    res=run(True)['dsp']
    assert res['pre_equals_tx'] and res['dual_active'] and res['btt']['last_bpm']==89.98
    words[76]=569
    assert decode(words)['btt']['score'] is None
    print('PASS host reader, partial/damaged/duplicate/conflicting frames, session reset, idle, both effects, BTT validity')
test()
