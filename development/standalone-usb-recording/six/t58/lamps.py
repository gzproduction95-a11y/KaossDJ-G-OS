"""Exercise the actual side reports, original lamp table and outgoing leaf bytes."""
from build58 import *
from t5.storage.regression import inherited
from raw_panel import PanelDesk,report,mask,A_KEYS,B_KEYS

# These indexes are decoded from the original event records. They are
# independent of the raw press bits and the display/assignment source IDs.
LAMP_IDS=([0x47,0x49,0x4b,0x50,0x52],[0x68,0x63,0x62,0x67,0x66])
KEYS=('Mode','Shift','Play','Sync','Cue')
def check(count):
    d=PanelDesk(count)
    report(d)
    for i,deck in enumerate((A_KEYS,B_KEYS)):
        for key,lamp in zip(KEYS,LAMP_IDS[i]):
            assert d.c.mem_read(0x20003b61+4*deck[key][1],1)==bytes([lamp])
    def bits():
        return tuple(bool(d.c.mem_read(base+(lamp&31)//8,1)[0]&(1<<(lamp&7)))
                     for base,deck in zip((0x20001be1,0x20001bc4),LAMP_IDS) for lamp in deck)
    keys=[mask(deck,name) for deck in (A_KEYS,B_KEYS) for name in KEYS]
    patterns=[0,*keys,keys[0]|keys[5],keys[0]|keys[6],keys[5]|keys[1],keys[0]|keys[5]|keys[1]|keys[6],
              keys[5]|keys[1]|keys[6],keys[1]|keys[6],0,sum(keys),0]
    for pattern in patterns:
        report(d,pattern)
        assert bits()==tuple(bool(pattern&k) for k in keys),(hex(pattern),bits())
    # Key lamps remain physical even when the corresponding slot is empty.
    assert not any(bits())
    print('PASS four transport keys and Loop/Hot Cue, both decks, individual and overlapping press/release',count,d.finish())

with base.isolated():
    _,c=base.candidate()
    print(c.hashes)
    with inherited(c):
        for n in (4,6):check(n)
