"""Exercise bottom-row controls in the existing T4 ARM model. No USB."""
import json
from pathlib import Path
from unittest.mock import patch
from validate import scope,m
from test_six import session6,six
from check_beat import Desk
from panel_side_controls import A_KEYS,B_KEYS
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0
root=Path(__file__).resolve().parents[2]
scope()
assert (root/'固件交付/DualDeck-T4/KaossDJ_1.06_DualDeck_T4.vsb').read_bytes()==m.vsb
assert (root/'固件交付/DualDeck-T4/DualDeck_T4_DSP.bin').read_bytes()==m.target
for count in (4,6):
    with patch.object(m,'session',session6 if count==6 else m.session):
        d=Desk()
    out=[]
    def see(c,*args):
        word=c.reg_read(UC_ARM_REG_R0)
        out.append(((word>>8)&255,word>>24))
    d.c.hook_add(UC_HOOK_CODE,see,begin=0x7780,end=0x7780)
    d.keys(0)
    d.clear()
    state=lambda:(m.read(d.c,0x20000e71,1),d.bpm(),m.read(d.c,0x20003170,8))
    initial=state()
    for side,keys in [('A',A_KEYS),('B',B_KEYS)]:
        for name in ('Play','Sync','Cue'):
            bit,event=keys[name]
            out.clear()
            for v in (1,1,0): d.keys(v<<bit)
            print(count,side,name,out,d.wire.hex(),state()==initial)
            assert out==[(event,127),(event,0)] and not d.wire and state()==initial
    for side,indices in enumerate(((0x27,0x28),(0x56,0x57))):
        touch,pos=indices
        out.clear()
        for val in (95,148,254,255,1,2,0):
            body=bytes([0,0,val if not side else 0,val if side else 0])
            d.c.mem_write(0x20001bbc,body+bytes([val,0,0,0]))
            d.run(0xa03c);d.run(0x76d0)
        print(count,side,out,d.wire.hex())
        assert [e[1] for e in out if e[0]==touch]==[127,0]
        assert [e[1] for e in out if e[0]==pos]==[94,147,253,254,0,1]
        assert not d.wire and state()==initial
    expected=m.stage if count==4 else m.stage[:-276]+six(m.stock)+bytes(1)
    with patch.object(m,"stage",expected):
        print('PASS T4',count,'channels, 6 transport buttons and 2 single-finger wheel wraps',d.finish())
