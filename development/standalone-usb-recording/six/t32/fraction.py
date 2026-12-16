"""Fractional tempo tests using the audio inputs, without writing a tempo candidate."""
from test_meter_32 import *
if __name__=='__main__':
    init()
    for kind in range(4):
        for deck in (m.A,m.B):
            raw,applied=case(kind,deck,int(deck==m.B),a=123.42,b=135.78)
            assert applied==(12340 if deck==m.A else 13580),(kind,deck,raw,applied)
    print('PASS fractional samples, both decks, all four paths')
