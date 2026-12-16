"""Replay a central touch then a right-side hit from fresh panel state."""
from candidate52 import candidate, isolated,T51
from raw_panel import report,PanelDesk,m,start,stop,inherited
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_PC
from struct import unpack,pack
def replay(c,cnt):
    with inherited(c):
        d=PanelDesk(cnt); q=m.word(d.c,0xc964)+12
        print('queue',hex(q),m.read(d.c,q,12).hex())
        for k in range(6):
            d.time(10000*k+250)
            report(d)
            d.program(52)
            d.clear()
            d.event(8,64);d.event(9,64);d.touch(True)
            print('press XY',d.wire.hex())
            assert b'\xb6\x5c\x7f' in d.wire
            d.clear()
            report(d,wheels=(0,166))
            print('press jog',d.wire.hex())
            assert d.wire==start(2,42)
            d.clear()
            report(d,wheels=(0,0))
            assert d.wire==stop(2)
            d.touch(False)
            d.event(2,0);d.event(2,127)
            assert d.wire.endswith(bytes.fromhex('b61600b6167f'))
        print('PASS press and release, then Master zero/full',cnt,d.finish())
if __name__=='__main__':
    with isolated():
        _,c=candidate()
        D=T51.parent/'DualDeck-T5.2'
        assert c.vsb==next(D.glob('*.vsb')).read_bytes() and c.dsp==next(D.glob('*.bin')).read_bytes()
        for cnt in [4,6]:replay(c,cnt)
