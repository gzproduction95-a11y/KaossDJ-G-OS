"""Re-test each *first* key when USB MIDI is artificially backlogged."""
from candidate51 import isolated,candidate
from raw_panel import PanelDesk,report,m,A_KEYS,B_KEYS,mask,inherited,target
from unicorn.arm_const import UC_ARM_REG_PC,UC_ARM_REG_LR
from unicorn import UC_HOOK_CODE
def probe(c,guard):
    with inherited(c):
        for count in [4,6]:
            d=PanelDesk(count)
            report(d)
            d.clear()
            # Fill both stock output queues with valid 3-byte CCs. USB MIDI
            # endpoint is deliberately not serviced during these gestures.
            q=0x20002b00
            def free():
                return (m.read(d.c,q,1)[0]-m.read(d.c,q+2,1)[0]-1)&255
            d.c.mem_write(0x2000078c,b'\xb7\x0e\x01')
            for i in range(500):
                if free()<3:
                    d.run(0xb2e8)
                    if free()<3:break
                d.run(0xb50c,0x2000078c,3)
                d.run(0xb2e8)
            print('pending before controls, outputs',count,'messages submitted',i,'free',free())
            assert 0<=free()<3 and i<499
            print("free",free(),"stage immutable",m.read(d.c,0x20004370,1616)==c.dsp[0x8b000:0x8b000+1616])
            counters=[]
            def wait(cpu,addr,*_):
                counters.append(addr)
                if len(counters)==32:cpu.emu_stop()
            d.c.hook_add(UC_HOOK_CODE,wait,begin=0xb526,end=0xb526)
            memory=bytes(d.c.mem_read(0x20000000,0x6000))
            context=d.c.context_save()
            def restore():
                d.c.mem_write(0x20000000,memory)
                d.c.context_restore(context)
                counters.clear()
                d.clear()
            for tab in (A_KEYS,B_KEYS):
                for name in ('Play','Cue','Sync'):
                    restore()
                    try:report(d,mask(tab,name))
                    except AssertionError:
                        pc=d.c.reg_read(UC_ARM_REG_PC)
                        assert not guard and pc==0xb526 and len(counters)==32,(hex(pc),len(counters),hex(d.c.reg_read(UC_ARM_REG_LR)))
                        print('T5 waits at',hex(pc),name)
                    else:
                        assert guard and not d.wire
                        report(d)
                        assert not d.wire
                        print('Guard skips',name)
            for i in [0,1]:
                restore()
                try:
                    for a in [94,98,104,136,0]:
                        report(d,wheels=(0,a) if i else (a,0))
                except AssertionError:
                    pc=d.c.reg_read(UC_ARM_REG_PC)
                    assert not guard and pc==0xb526 and len(counters)==32,(hex(pc),len(counters),hex(d.c.reg_read(UC_ARM_REG_LR)))
                    print('T5 wheel waits at',hex(pc))
                else:
                    assert guard and d.wire.endswith(bytes([0xb6,0x78,0x12+i]))
                    print('Guard wheel start and stop',d.wire.hex())
            restore()
            try:d.event(2,89)
            except AssertionError:
                assert not guard and len(counters)==32
                print('Master independently stalls when queue saturated',d.wire.hex(),hex(d.c.reg_read(UC_ARM_REG_PC)))
            else:
                assert guard and d.wire==bytes([182,22,89]),d.wire.hex()
                print('PASS Master while full',d.wire.hex())
                for value in (0,1,64,127):
                    d.clear()
                    d.event(2,value)
                    assert d.wire==bytes([182,22,value])
                print('PASS volume 0/1/64/127')
if __name__=='__main__':
    probe(target()[1],False)
    with isolated():probe(candidate()[1],True)
