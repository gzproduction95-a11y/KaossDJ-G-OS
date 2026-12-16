from press import *
from unittest.mock import patch
import check_ep0
from build53 import candidate,isolated
def trial(c,channels,release):
    with inherited(c):
        d=PanelDesk(channels);q=m.word(d.c,0xc964)+12
        report(d);d.program(52);d.event(8,64);d.event(9,64);d.touch(True)
        d.clear();d.s.link.uart_credit=0
        cnt=0
        def queue():
            h,t,n=unpack('<3H',d.c.mem_read(q,6))
            return (t-h)%n
        def hook(cpu,*_):
            nonlocal cnt
            cnt+=1
            if cnt==release:d.s.link.uart_credit=None
        for i in range(40):d.event(2,1+i)
        before=queue()
        d.c.hook_add(UC_HOOK_CODE,hook,begin=0xc7b6,end=0xc7b6)
        base=check_ep0.__dict__['RETURN']
        original=d.c.emu_start
        def expanded(pc,end,*a,**kwargs):
            assert end==base and kwargs['count']==40000
            return original(pc,end,*a,timeout=5000000,count=500000)
        with patch.object(d.c,'emu_start',expanded):
            report(d,wheels=(0,166))
        print('bytes before',before,'after',queue(),'attempts',cnt,'sent',len(d.wire),'release',release,flush=True)
        assert before==120
        if release:
            assert queue()==0 and bytes(d.wire).endswith(start(2,42)) and len(d.wire)==132
        else:assert cnt==4096 and queue()==120 and not d.wire
        d.s.link.uart_credit=None
        report(d,wheels=(0,0))
        d.touch(False);d.event(2,0);d.event(2,127)
        assert d.wire.endswith(bytes.fromhex('b61600b6167f')) and not queue()
with isolated():
    _,c=candidate()
    print(c.hashes)
    for k in [4,6]:
        replay(c,k)
        for release in [16,0]:trial(c,k,release)
    print('PASS pressure and recovery 4/6')
