"""Run the delivered files again, including repeated streaming and missing USB service."""
from build import *
import check as m
from package import FINAL
import pause_probe as pause
from unittest.mock import patch
from check_master_usb_session import Session
from unicorn.arm_const import UC_ARM_REG_SP
from unicorn import UC_HOOK_CODE
from struct import unpack
m.vsb=(FINAL/VSB).read_bytes()
m.target=(FINAL/BIN).read_bytes()
v,b,m.stage,m.boot,m.entries=build()
assert (v,b)==(m.vsb,m.target)
print(sha256(v).hexdigest(),sha256(b).hexdigest())
def play(s,on):
    assert s.pipe.transfer(m.request(1,11,int(on),2))==b''
    assert s.pipe.transfer(m.request(0x81,10,index=2,length=1))==bytes([on])
def both(s):
    m.choose(s,m.A);m.choose(s,m.B)
    s.cpu.mem_write(m.GAIN+2,pack('<hh',8192,8192))
s=m.session()
low=[0x20006000]
def observe(c,*args):low[0]=min(low[0],c.reg_read(UC_ARM_REG_SP))
watch=s.cpu.hook_add(UC_HOOK_CODE,observe)
for turn in range(12):
    if turn%3==1:play(s,True)
    seed=s.start()
    if turn%3==2:play(s,True)
    s.ack(seed,2);s.ack(seed,3)
    if not turn:both(s)
    s.level(8192)
    for tick in range(48):
        x=(123456+turn*1024,-234560,345678,-456789)
        if turn%3 and tick in (0,1,12,24,36):m.playback_packet(s.pipe,x*48)
        s.cpu.mem_write(m.INPUT,pack('<16i',*((1234567,2345678,0x440000,0x550000)*4)))
        s.pipe.service(m.LOCAL_GUARD)
        if turn%3 and tick>=2:
            row=unpack('<4i',m.read(s.cpu,m.OUTPUT,16))
            assert row[0]==x[0]<<8 and row[2:]==(x[2]<<8,x[3]<<8),(turn,tick,row)
    if turn%3:play(s,False)
    s.pipe.service(m.LOCAL_GUARD)
    assert s.clock(4)==b''
    s.stream(False)
    assert s.clock(64)==m.command(seed,8192,126)+m.POLL
    s.ack(seed,10)
    for _ in range(4):s.pipe.service(m.LOCAL_GUARD)
    assert s.clock(64)==m.command(seed,8192,127)+m.POLL
    s.ack(seed,26);s.ack(seed,32)
    assert s.clock(64)==b'' and m.word(s.cpu,m.CONTEXT)==0
    s.level(6001)
    if not turn:s.cpu.hook_del(watch)
assert low[0]>=base.STACK_FLOOR
print('PASS 12 sessions, 4 per order, no stale USB samples on reopening. First pass SP low',hex(low[0]))
def feed(s,ms):
    if ms==0:play(s,True);both(s)
    m.playback_packet(s.pipe,(10000,-20000,30000,-40000)*(47+ms%3))
old=next(PRIOR.glob('*.vsb')).read_bytes()
prior=next(PRIOR.glob('*.bin')).read_bytes()
def real_session(stock,app,boot,unused,**kw):
    return Session(stock,app,boot,m.stage,**kw)
for missed in range(6):
    before=pause.run_pause(old,prior,m.boot,128,missed,lambda c:None)
    with patch.object(pause,'Session',real_session),patch.object(pause,'duplex_configuration',four):
        now=pause.run_pause(v,b,m.boot,128,missed,lambda c:None,between=feed)
    assert before==now
    print('PASS same IN data as R10.3, skipped SOF',missed,'peak/first mismatch',now[:2])
