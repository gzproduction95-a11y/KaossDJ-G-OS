"""T52 panel UART full case is deliberate fault injection, not a board reading."""
from press import *
def trial(c,stalled,release):
    with inherited(c):
        d=PanelDesk(4);q=m.word(d.c,0xc964)+12
        report(d);d.program(52);d.event(8,64);d.event(9,64);d.touch(True)
        d.clear();d.s.link.uart_credit=0
        cnt=0
        def queue():
            h,t,n=unpack('<3H',d.c.mem_read(q,6))
            return (t-h)%n
        def hook(cpu,*_):
            nonlocal cnt
            cnt+=1
            if cnt==16 and release:d.s.link.uart_credit=None
            if cnt==32:cpu.emu_stop()
        if stalled:
            for i in range(40):d.event(2,1+i)
        before=queue()
        d.c.hook_add(UC_HOOK_CODE,hook,begin=0xc79c,end=0xc79c)
        try:report(d,wheels=(0,166))
        except AssertionError:
            assert stalled and not release and cnt==32 and queue()==127
        print('bytes before',before,'after',queue(),'retry branch visits',cnt,'sent',len(d.wire),'artificial transfer pause released',release)
        if not stalled:
            assert before==0 and queue()==12 and cnt==1
        elif release:
            assert before==120 and queue()==0 and bytes(d.wire).endswith(start(2,42))
        else:assert cnt==32
if __name__=='__main__':
    with isolated():
        _,c=candidate()
        print(c.hashes)
        for stalled,release in [(False,False),(True,False),(True,True)]:trial(c,stalled,release)
        print('PASS only deliberate UART starvation under load makes the panel wait; resumes when TX proceeds')
