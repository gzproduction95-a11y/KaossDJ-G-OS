"""Test native Cortex-M4 VSB code. UART transport is trapped. Screen and post-timeout return use native code.
No device IO. Run from six with . t51/env.sh && bash t5/control/env.sh -m tempo.verify_tempo
"""
from pathlib import Path
from struct import pack, unpack
import sys
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_LR, UC_ARM_REG_PC
from tempo import T5, RANGES, patch
from inspect_spi_dump import factory_word_sum

BPM=0x20000e94
RAW=0x20003200
STATE=0x200028dc
SCREEN=0x20002a08
STOP=0x10000
STACK=0x20005fa0

def expected(x):
    whole, digit = divmod((x+5)//10, 10)
    return 100*whole + (0 if digit<4 else 50 if digit<7 else 100)

class Em:
    def __init__(self,vsb):
        self.c=c=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
        c.mem_map(0,0x20000)
        c.mem_map(0x20000000,0x10000)
        c.mem_write(0x5000,vsb[256:])
        self.segments=bytes(c.mem_read(0xfae0,10))
        self.wire=[]
        self.restored=0
        def trap(c,addr,*_):
            if addr==0xc7a2:
                self.wire.append(bytes(c.mem_read(c.reg_read(UC_ARM_REG_R0),c.reg_read(UC_ARM_REG_R1))))
            else:
                self.restored+=1
                return
            c.reg_write(UC_ARM_REG_PC,c.reg_read(UC_ARM_REG_LR))
        for addr in (0xc7a2,0x601c):
            c.hook_add(UC_HOOK_CODE,trap,begin=addr,end=addr)
    def call(self,address):
        c=self.c
        c.reg_write(UC_ARM_REG_SP,STACK)
        c.reg_write(UC_ARM_REG_LR,STOP|1)
        c.emu_start(address|1,STOP,count=4000)
        assert c.reg_read(UC_ARM_REG_PC)==STOP
    def commit(self,raw):
        c=self.c
        c.mem_write(RAW+32,pack('<I',raw))
        c.mem_write(STACK+20,pack('<I',STOP|1))
        c.reg_write(UC_ARM_REG_R4,RAW)
        c.reg_write(UC_ARM_REG_R5,RAW-144)
        self.wire.clear()
        self.call(0xfa88)
    def fields(self):
        return unpack('<B3xI8x2xhhh',self.c.mem_read(STATE,24))
    def leds(self):
        return tuple(int.from_bytes(self.c.mem_read(SCREEN+i*8,4),'little') for i in range(5))
    def pattern(self,x):
        digits=f'{x//10:03}' if x<10000 else f'{x//100:03}'
        dot=1<<23 if x<10000 else 1<<15 if x%100==50 else 0
        return sum(self.segments[int(n)]<<(24-i*8) for i,n in enumerate(digits))|dot
    def tick(self):
        self.call(0xa818)

def period(x):
    return (6000000 + x//2)//x

def all_values(old,new):
    e=Em(new)
    for raw in range(4000,30001):
        e.commit(raw)
        x=expected(raw)
        p=period(x)
        assert e.c.mem_read(BPM,2)==pack('<H',x)
        assert e.wire==[bytes((0xb6,0x12,x>>8,0x32,(x>>1)&127))],(raw,e.wire)
        assert e.fields()==(1,p*4,p//4,p-1,p),(raw,e.fields())
        assert e.leds()==(e.pattern(x),)*5,(raw,e.leds(),hex(e.pattern(x)))
    print('PASS 26001 auto releases 40.00..300.00, UART bytes, all five display banks and periods')
    e.c.mem_write(BPM,pack('<H',12000))
    for raw,mode,lock in [(0,0,0),(13997,1,0),(13997,0,1)]:
        e.c.mem_write(RAW-144+3,bytes([mode]))
        e.c.mem_write(RAW-144-8,pack('<H',lock))
        e.commit(raw)
        assert not e.wire and e.c.mem_read(BPM,2)==pack('<H',12000)
    print('PASS no result / MIDI In / external lock do not accept an automatic tempo')

def pulse_train(old,new):
    ref=Em(old)
    ref.commit(12350)
    assert ref.leds()==(ref.pattern(12450),)*5
    for _ in range(3800):ref.tick()
    assert ref.fields()==(1,1200,80,200,200),ref.fields()
    print('T5 native 123.5 display rounds to 124. Fixed interval = 201ms')
    for raw in (4000,6501,8998,9935,9999,11999,12350,13997,15000,19999,20500,30000):
        e=Em(new)
        e.commit(raw)
        x=expected(raw)
        p=period(x)
        lights=(e.pattern(x),)*5
        for i in range(4*p):
            if i==19:
                before=e.fields()
                e.call(0xa440)
                assert before==e.fields(), ('Tap-up refresh restarted',x)
            expected_leds=lights if i%p<p-p//4 else (0,)*5
            assert e.leds()==expected_leds,(x,i,e.leds(),expected_leds)
            assert not e.restored
            e.tick()
        assert e.restored==1 and e.fields()[0:2]==(0,0) and e.leds()!=lights,(raw,e.fields())
        print(f'PASS {raw/100:6.2f} -> {x/100:5.1f} 4 pulses x {p}ms and restore')
    e=Em(new)
    for bpm in (9000,12350,14950):
        e.c.mem_write(BPM,pack('<H',bpm))
        e.call(0xa440)
        assert e.fields()==(1,5000,-1,0,1)
        for _ in range(3800):e.tick()
        assert e.fields()==(1,1200,80,200,200)
        for _ in range(1200):e.tick()
    assert e.restored==3
    for mode in (0,2,3,7):
        e.c.mem_write(STATE,pack('<B3xI8x2xhhh',mode,1201,300,900,900))
        e.tick()
        assert e.fields()==(mode,1200,80,200,200)
    print('PASS manual display timeout, unrelated screen timers')

def panel(vsb,dsp):
    from t5.panel.check_panel import PanelDesk, extended_boot_budget, m, TAP
    from integrated import build6
    from unittest.mock import patch as override
    _,_,stage,ipl,entries=build6()
    with extended_boot_budget(), override.object(m,"target",dsp,create=True), override.multiple(m,vsb=vsb,stage=stage,boot=ipl,entries=entries,create=True):
        for count in (4,6):
            d=PanelDesk(count)
            for i,key in enumerate((m.A,m.B,m.B,m.A)):
                t=10000+i*22000
                raw=(8998,13997,12350,9999)[i]
                x=expected(raw)
                d.time(t)
                d.keys(TAP)
                d.keys(TAP|key)
                d.service(t+200)
                assert d.c.mem_read(RAW,1)==bytes([1 if key==m.A else 2])
                d.c.mem_write(RAW+32,pack('<I',raw))
                d.time(t+16000)
                d.keys(TAP if i%2 else key)
                d.service(t+16010)
                d.keys(0)
                d.service(t+16200)
                p=period(x)
                timer=unpack('<B3xI8x2xhhh',d.c.mem_read(STATE,24))
                assert d.bpm()==x and timer==(1,p*4,p//4,p-1,p),(count,i,x,d.bpm(),timer,d.wire.hex())
            d.finish()
            print('PASS native',count,'outputs, Tap+A/B both release orders')

if __name__=='__main__':
    old=T5.read_bytes()
    new=patch(old)
    if len(sys.argv)>1:
        image=Path(sys.argv[1]).read_bytes()
        for a,b in RANGES:
            assert image[a-0x4f00:b-0x4f00]==new[a-0x4f00:b-0x4f00]
        new=image
    assert not factory_word_sum(new[256:])
    pulse_train(old,new)
    all_values(old,new)
    panel(new,Path(sys.argv[2]).read_bytes() if len(sys.argv)>2 else next(T5.parent.glob('*.bin')).read_bytes())
