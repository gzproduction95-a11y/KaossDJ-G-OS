"""Watch USB MIDI traffic at the native 1.06 producer. Compare stalled host."""
from replay_panel import *
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_LR,UC_ARM_REG_PC
from struct import unpack
def scenario(c,rows,guard=False):
    with inherited(c):
        d=PanelDesk(4)
        queue=m.word(d.c,0xb6b0)+0x14
        def info():return unpack('<HHH',d.c.mem_read(queue,6))
        emitted=[]
        def see(cpu,*_):
            a,n=cpu.reg_read(UC_ARM_REG_R0),cpu.reg_read(UC_ARM_REG_R1)
            emitted.append((hex(cpu.reg_read(UC_ARM_REG_LR)),bytes(cpu.mem_read(a,n)).hex()))
        d.c.hook_add(UC_HOOK_CODE,see,begin=0xb50c,end=0xb50c)
        def fire(k=0,w=(0,0),sl=(0,0)):
            emitted.clear()
            d.clear()
            report(d,k|0x11110000,w,sl)
            return emitted
        print('base queue',hex(queue),info(),'data backing',hex(m.word(d.c,queue+8)))
        print('idle',fire(),info())
        for tab in (A_KEYS,B_KEYS):
            for name in ('Play','Cue','Sync'):
                print(name,fire(mask(tab,name)),info(),d.wire.hex())
                fire()
        for w in [(94,0),(95,0),(0,0),(0,103),(0,108),(0,0)]:
            print(w,fire(w=w),info(),d.wire.hex())
        for i,r in enumerate(rows):
            before=info()
            try:fire(w=r[2:4],sl=r[:2])
            except AssertionError:
                if guard: raise
                print('No host servicing USB MIDI. Stopped at',i,r.hex(),before,info(),emitted,hex(d.c.reg_read(UC_ARM_REG_PC)))
                return
        assert guard and info()[1]==6,info()
        print('PASS completed stalled-host case',info())
if __name__=='__main__':
    rows=read()
    scenario(target()[1],rows)
    with isolated():scenario(candidate()[1],rows,True)
