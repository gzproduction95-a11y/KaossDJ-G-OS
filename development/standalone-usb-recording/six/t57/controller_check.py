"""Controller entry, raw inputs and MIDI regression. No physical device."""
from nv import *
from raw_panel import report
from types import SimpleNamespace
from dataclasses import replace
from t52.blink.verify import ordinary_display
from accept51 import midi
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1
def run(c):
    p=m.prepare_capture(m.stock,c.vsb[256:],controller=True,initialize=True,boot=c.ipl)
    cpu=p.cpu
    assert cpu.mem_read(0x20000e70,1)==b'\1'
    for a in (0x200049f0,0x20004a40):assert read(cpu,a)==0
    def guard(*args):raise AssertionError('Standalone entry reached')
    for a,b in [(0x20004370,0x200049bb),(0x20005a80,0x20005d0f)]:
        cpu.hook_add(UC_HOOK_CODE,guard,begin=a,end=b)
    events=[]
    for a in (0x7780,0xb50c,0xc7a2):
        def watch(cpu,addr,*_):
            x=cpu.reg_read(UC_ARM_REG_R0)
            events.append((addr,x if addr==0x7780 else bytes(cpu.mem_read(x,cpu.reg_read(UC_ARM_REG_R1)))))
        cpu.hook_add(UC_HOOK_CODE,watch,begin=a,end=a)
    def trigger(bits):
        m.buttons(SimpleNamespace(cpu=cpu,pipe=p),bits)
        p.service(0x76d0)
    states=[]
    for q in (A_KEYS,B_KEYS):
        for mod in ('Shift','Mode'):
            x=mask(q,mod)
            for target in (A_KEYS,B_KEYS):
                for k in ('Play','Sync','Cue','Shift','Mode'):
                    y=mask(target,k)
                    cpu.mem_write(0x20004364,pack('<I',100))
                    trigger(x);trigger(x|y)
                    cpu.mem_write(0x20004364,pack('<I',2800))
                    trigger(x);trigger(0)
                    states.append(bytes(cpu.mem_read(0x20000e70,0x210))+bytes(cpu.mem_read(0x200028dc,40)))
    assert read(cpu,0x200049f0)==0 and read(cpu,0x20004a40)==0
    assert {0x3f,0x6e,0x4e,0x7d}<={(v>>8)&255 for a,v in events if a==0x7780}
    print('Controller',len(states),'combinations,',len(events),'events / transfers')
    return states,events,m.controller_packets(p)
with base.isolated():
    _,c=base.candidate()
    print(c.hashes)
    old=replace(c,vsb=V56,dsp=BIN56)
    assert run(c)==run(old)
    assert ordinary_display(c,True)==ordinary_display(old,True)
    assert midi(c,False,1)==midi(old,False,1)
    stream=0x7fffe
    assert c.dsp[0x80000:0x8b000]==BIN56[0x80000:0x8b000]
    assert c.dsp[:stream]==BIN56[:stream]
    print('PASS Controller T5.6 vs T5.7, no panel overlay or EEPROM execution, DSP base and extensions identical, end of base',hex(stream))
