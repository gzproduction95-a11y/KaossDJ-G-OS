"""Additional release checks. No real USB. Time below is the simulated timer."""
from check_beat import Desk,m,build,pack,sha256
from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R2, UC_ARM_REG_R3
from struct import unpack
from unittest.mock import patch
m.vsb,m.target,m.stage,m.boot,m.entries=build()
print(sha256(m.vsb).hexdigest(),sha256(m.target).hexdigest())

def interrupts():
 d=Desk()
 writes=[]
 for n in [4,5,6,15,16,17,31,47,63,95,111,139,155]:
    for a,b in [(0xdbcc,0x3d40),(0xdc34,0x3da8)]:
        # Compare register writes, same initial value for both calls.
        def check(site):
            events=[]
            hook=d.c.hook_add(UC_HOOK_MEM_WRITE,lambda c,x,r,size,v,u:events.append((r,size,v)),begin=0xe000e000,end=0xe000efff)
            d.run(site,n)
            d.c.hook_del(hook)
            return events
        actual=check(a)
        assert actual and actual==check(b),(n,hex(a),actual)
        writes.append(actual)
 print('PASS IRQ trampoline 26 control register writes match IPL routines')

def ack(d):
 if d.p.registers[0x122]&1:
    d.p.registers[0x122]=0;d.c.mem_write(0x200018bf,bytes(1));d.run(0xaf92)
def timed():
 for bpm in [4000,8735,12000,17400,30000]:
    d=Desk()
    d.run(0xdaa6);ack(d)
    start=0xfffffc00
    d.time(start);d.c.mem_write(0x20000e94,pack('<H',bpm))
    d.mode(2)
    times=[]
    for i in range(0,4000,4):
        d.tx.clear();d.service(start+i);d.run(0xdaa6);ack(d)
        if b'\x0f\xf8\0\0' in bytes(d.tx):times.append(i)
    expected=[j*1000000//bpm for j in range(120) if j*1000000//bpm<3997]
    assert len(times)==len(expected) and all(0<=y-x<4 for x,y in zip(expected,times)),(bpm,times,expected)
    print('PASS rollover',bpm/100,'BPM pulses',len(times),'at 1 ms polling')
def mix():
 d=Desk()
 d.mode(2)
 d.run(0xdaa6);ack(d)
 service=d.p.service
 step=0
 from check_ep0 import SERVICE_EP0,ControlPipe
 def drive(addr=SERVICE_EP0,*args,**kwargs):
    nonlocal step
    if addr==0x76d0:return ControlPipe.service(d.p,addr,instruction_limit=400000)
    result=service(addr,*args,**kwargs)
    if addr==m.LOCAL_GUARD:
        if step%12==0:
            d.service(step//3)
            d.run(0xdaa6);ack(d)
        step+=1
    return result
 with patch.object(m,'session',lambda:d.s),patch.object(d.p,'service',drive):
    m.audio(3)
 pulses=bytes(d.tx).count(b'\x0f\xf8\0\0')
 assert pulses>=2 and step>=576,(pulses,step)
 print('PASS interleaved audio and MIDI',step,pulses,d.finish())
if __name__=='__main__':interrupts();mix();timed()
