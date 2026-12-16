"""Re-run native saturation, path parity and the full integrated suite."""
from verify_arm51 import *
from busy_panel import probe
from upgrade51 import check
from dataclasses import replace
from t5.storage.regression import inherited
from raw_panel import PanelDesk,m
from first51 import candidate as original
from unicorn import UC_HOOK_CODE
from struct import pack,unpack
from t5.storage.qualify import replay

def midi(c,reference,mode):
    with inherited(c):
        d=PanelDesk(4)
        cpu=d.c
        cpu.mem_write(0x20000e70,bytes([mode]))
        q=0x20002b00
        base=m.word(cpu,q+8)
        assert base==0x20003ff8
        data=bytes((33+i)%128 for i in range(256))
        cpu.mem_write(0x2000078c,data)
        sample=[]
        for configured in (0,1):
            cpu.mem_write(0x20004338,bytes([configured]))
            for head in (0,1,127,253,255):
                for size in (0,1,2,3,4,7,9,11,12,63,127,254,255):
                    cpu.mem_write(q,pack('<HH',head,head))
                    cpu.mem_write(base,bytes([255])*256)
                    d.run(0xb50c,0x2000078c,size)
                    result=bytes(cpu.mem_read(base,256))
                    ordered=result[head:]+result[:head]
                    n=size if configured else 0
                    assert ordered==data[:n]+bytes([255])*(256-n),(size,head,mode,configured)
                    assert unpack('<HH',cpu.mem_read(q,4))==(head,(head+n)%256)
                    sample.append(ordered)
        # Full controller ring: both stock services must still be called.
        if mode:
            calls=[]
            def pump(cpu,pc,*_):
                calls.append(pc)
                if pc==0xb2e8:
                    cpu.mem_write(q,pack('<HH',0,0))
            for a in (0xb2e8,0xb33c):
                cpu.hook_add(UC_HOOK_CODE,pump,begin=a,end=a)
            cpu.mem_write(q,pack('<HH',1,0))
            d.run(0xb50c,0x2000078c,3)
            assert calls==[0xb2e8,0xb33c] and bytes(cpu.mem_read(base,3))==data[:3],calls
        print('PASS MIDI producer',len(sample),'ordinary transfers, mode',mode,'reference',reference,'controller pumped' if mode else '')
        return sample
if __name__=='__main__':
    prev=target()[1]
    with isolated():
        b,c=candidate()
        print('FINAL EXERCISE',c.hashes)
        before=original()[1]
        assert before.hashes[0].startswith('769c9d5d') and before.dsp==c.dsp
        assert all(x==y or i in (270,271) or 0xb50c<=i+0x4f00<0xb544 for i,(x,y) in enumerate(zip(c.vsb,before.vsb)))
        for mode in (0,1):
            assert midi(prev,True,mode)==midi(c,False,mode)
        probe(c,True)
        check(c)
        review(b,c,['raw','tempo','panel','mcu','beat','stress','six','chain','replay','extra','snap','probe','btt','read','package'])
        replay.verify_ipl(c.vsb,c.rollback_vsb)
        replay.verify_ipl(c.vsb,(T5/'原厂恢复'/'KaossDJ_v0106.vsb').read_bytes())
        print('PASS candidate verification complete',c.hashes)
