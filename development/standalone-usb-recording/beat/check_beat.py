"""Linked T2 event dispatcher, real MIDI output queue and simulated hardware."""
import check as m
from build import *
from struct import unpack
from unicorn.arm_const import UC_ARM_REG_SP
TAP=1<<29
MODE=1<<8
ON=b'\xb6\x5c\x7f'
OFF=b'\xb6\x5c\0'
class Desk:
 def __init__(self):
    self.s=m.session()
    self.c,self.p=self.s.cpu,self.s.pipe
    self.wire=self.s.link.wire
    self.low=0x20006000
    self.tx=[]
    def stack(c,*args):self.low=min(self.low,c.reg_read(UC_ARM_REG_SP))
    self.stack=self.c.hook_add(m.UC_HOOK_CODE,stack)
    from unicorn import UC_HOOK_MEM_WRITE
    self.c.hook_add(UC_HOOK_MEM_WRITE,lambda c,access,a,size,v,u:self.tx.append(v&255),begin=0x40050028,end=0x40050028)
    self.run(0x7a84);self.service(0)
    self.wire.clear()
 def run(self,addr,a=0,b=0):
    self.c.reg_write(m.UC_ARM_REG_R0,a);self.c.reg_write(m.UC_ARM_REG_R1,b)
    try:self.p.service(addr)
    except Exception:
        print("stopped",hex(self.c.reg_read(m.UC_ARM_REG_PC)),m.read(self.c,0x20000e71,1).hex());raise
 def time(self,t):
    self.c.mem_write(0x20004364,pack('<I',t&0xffffffff))
 def service(self,t):
    self.time(t)
    self.run(m.entries['duplex_service']&~1)
    self.run(0x76d0)
 def event(self,k,v):
    self.run(0x7780,(v<<24)|(k<<8));self.run(0x76d0)
 def keys(self,mask):
    m.buttons(self.s,mask);self.run(0x76d0)
 def mode(self,count):
    self.keys(MODE)
    for _ in range(count):self.keys(MODE|TAP);self.keys(MODE)
    self.keys(0)
 def midi(self,t,v):
    self.time(t);self.run(m.GUARD_BASE+16,0,v);self.service(t)
 def pulse(self,i):
    self.midi(100+round(i*250/3),248)
 def sync(self):
    self.midi(90,250)
    for i in range(48):self.pulse(i)
    assert self.bpm()==12000
 def program(self,n):
    self.c.mem_write(0x20000e71,bytes([n-1]))
 def bpm(self):
    return unpack('<H',m.read(self.c,0x20000e94,2))[0]
 def touch(self,down):
    self.event(7,127 if down else 0)
 def clear(self):
    self.wire.clear()
 def finish(self):
    assert self.low>=FLOOR
    assert m.read(self.c,base.SUPERVISED_BASE,len(m.stage))==m.stage
    return hex(self.low)

def looper():
 d=Desk();d.sync()
 for j,n in enumerate(range(1,121)):
    d.run(0xdaa6);d.p.registers[0x122]=0;d.c.mem_write(0x200018bf,bytes(1));d.run(0xaf92)
    d.program(n)
    d.clear()
    d.event(8,66);d.event(9,95);d.touch(True)
    assert d.wire.startswith(bytes.fromhex('b60c42b60d5f'))
    if 66<=n<=86:
        assert ON not in d.wire,(n,d.wire.hex())
    else:assert ON in d.wire,(n,d.wire.hex())
    d.pulse(48+24*j)
    assert d.wire.count(ON)==1,(n,d.wire.hex())
    d.event(8,45)
    assert b'\xb6\x0c\x2d' in d.wire
    d.touch(False)
    assert d.wire.count(OFF)==1
    for k in range(1,24):d.pulse(48+24*j+k)
 print('PASS 21 quantized, 99 immediate, each with XY and release. Lowest SP',d.finish())
 for act in ['release','stop','jump','switch','timeout','hold','lost pulse','restart']:
    d=Desk();d.program(67);d.sync()
    if act=='hold':d.event(0x18,127);d.event(0x18,0)
    d.clear();d.touch(True)
    assert ON not in d.wire
    if act in ('release','hold'):d.touch(False)
    if act=='switch':d.event(6,1)
    if act=='stop':d.midi(4060,252)
    if act=='jump':
        for v in [242,4,0,251]:d.midi(4060,v)
    if act=='restart':d.midi(4060,250)
    if act=='timeout':d.service(6070)
    elif act=='lost pulse':d.pulse(49)
    else:d.pulse(48)
    assert d.wire.count(ON)==int(act=='hold'),(act,d.wire.hex())
    if act=='hold':assert OFF in d.wire
    d.finish()
 print('PASS release, Hold, stop, start, SPP, program change, timeout, missing clock')
def taps():
 d=Desk();d.program(77)
 d.time(100);d.keys(TAP);d.time(110);d.keys(0)
 assert d.bpm()==12000,d.bpm()
 for k in [1,2,3]:
    d.time(100+2400*k);d.keys(TAP);d.time(210+2400*k);d.keys(0)
    assert d.bpm()==10000,d.bpm()
 for sign,target in [(1,20000),(1,20000),(127,10000),(127,5000),(127,5000)]:
    d.keys(TAP);d.event(6,sign);d.event(6,sign);d.keys(0)
    assert d.bpm()==target,(sign,target,d.bpm())
 assert m.read(d.c,0x20000e71,1)==bytes([76])
 d.keys(TAP);d.service(15000);d.keys(0)
 assert d.bpm()==5000
 d.sync();d.keys(TAP);d.event(6,1);d.keys(0)
 assert d.bpm()==12000
 print('PASS taps 100 BPM, scale up/down once, bounds, long hold and external lock. Lowest SP',d.finish())
def send_clock():
 d=Desk();d.program(67);d.run(0xdaa6)
 d.mode(2)
 print('MIDI enabled',m.read(d.c,0x200018bc,8).hex())
 d.clear()
 for t in range(0,4000,4):
    d.service(t)
    d.run(0xdaa6)
    if t==120:d.touch(True);assert ON not in d.wire
    if t==2008:assert d.wire.count(ON)==1;d.touch(False)
    if d.p.registers[0x122]&1:
        d.p.registers[0x122]=0;d.c.mem_write(0x200018bf,bytes(1));d.run(0xaf92)
 print('FIFO count',len(d.tx),bytes(d.tx[:12]).hex())
 assert bytes(d.tx).count(bytes.fromhex('0ff80000'))==48
 assert not any(bytes((15,x,0,0)) in bytes(d.tx) for x in (250,251,252))
 d.service(4000);d.run(0xdaa6)
 assert m.read(d.c,0x200018bf,1)==bytes([1])
 before=m.read(d.c,0x200018ec,12)
 for t in range(4004,8400,8):
    d.service(t);d.run(0xdaa6)
 assert before==m.read(d.c,0x200018ec,12)
 print('PASS USB clock',d.finish(),'Out Looper, no transport, one second of busy endpoint')
def modes():
 d=Desk()
 for n,label in enumerate([0x064c00,0x3f3c7800,0x3f696900,0x6f3c7800]):
    if not n:d.keys(MODE)
    d.keys(MODE|TAP);d.keys(MODE)
    assert m.word(d.c,m.word(d.c,m.DISPLAY))==label
    d.service(100*n);d.run(0xdaa6)
 d.keys(0)
 assert bytes.fromhex('0ff80000') not in bytes(d.tx)
 d.mode(1)
 def adjust(t):
    d.time(t);d.keys(TAP);d.event(6,1);d.keys(0)
 adjust(400);assert d.bpm()==12000
 d.sync();d.service(6000);adjust(6100);assert d.bpm()==12000
 d.mode(2);adjust(6200);assert d.bpm()==24000
 for i in range(49):d.midi(6300+i*100,248)
 assert d.bpm()==24000
 d.mode(1)
 for i in range(49):d.midi(12000+i*100,248)
 assert d.bpm()==10000
 d.service(18500);adjust(18600);assert d.bpm()==20000
 seen=[]
 d.c.hook_add(m.UC_HOOK_CODE,lambda c,*a:seen.append(c.reg_read(m.UC_ARM_REG_R0)),begin=0xea60,end=0xea60)
 for k in (m.A,m.B):
    for mask in (TAP,TAP|k,k,0,TAP,TAP|k,TAP,0):d.keys(mask)
 assert not seen,seen
 for t in (19000,21460,23800,26260):
    d.time(t);d.keys(TAP);d.time(t+100);d.keys(0)
 assert d.bpm()==10000,d.bpm()
 print('PASS four previews, In wait, OFF ignores, Aut fallback, Tap + A/B mute suppression, 4-tap smoothing',d.finish())
if __name__=='__main__':
 m.vsb,m.target,m.stage,m.boot,m.entries=build()
 print(sha256(m.vsb).hexdigest(),sha256(m.target).hexdigest())
 modes();send_clock();taps();looper()
