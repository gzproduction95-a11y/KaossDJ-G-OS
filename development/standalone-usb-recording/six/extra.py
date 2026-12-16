from test_six import *
from check_beat import TAP
import render as bf
def irq6():
 def make(stock,app,boot,stage,**kw):
    assert app==m.vsb[256:] and kw['external_image']==m.target
    return session6()
 def feed(p,samples):
    packet(p,[(32000,-32000,10000,-10000,-16666,16667)]*(len(samples)//2))
 with patch.object(m.irq,'Session',make):
    for first in (True,False):
        m.irq.run(m.vsb,m.target,m.stage,m.boot,feed,duplex=True,playback_first=first)
 print('PASS six-channel, both stream orders, USB IN 288 bytes per slot')
def alone():
 s=session6()
 assert s.pipe.transfer(m.request(1,11,1,2))==b''
 for i in range(12):
    sent=s.clock()
    if sent:break
 print('Output-only start',sent.hex(),m.word(s.cpu,m.CONTEXT),m.word(s.cpu,m.CONTEXT+4))
 if sent:
    seed=m.word(s.cpu,m.CONTEXT)
    assert sent==m.command(seed,6001,m.AUTO_DELAY)
    s.ack(seed,2);s.ack(seed,3)
    m.choose(s,m.A);m.choose(s,m.B)
    s.cpu.mem_write(m.GAIN+2,pack('<hh',8192,8192))
    s.cpu.mem_write(m.RATE_REQUEST-1,b'\1')
    for i in range(4):
        if i<2:packet(s.pipe,frames()[:48])
        s.pipe.service(m.LOCAL_GUARD)
        if i>=2:
            for j in range(4):
                actual=unpack('<4I',m.read(s.cpu,m.OUTPUT+j*16,16))
                assert tuple(x&~255 for x in actual)==carrier(j,frames()[4*(i-1)+j])
    print('PASS playback alone')
if __name__=='__main__':
 init();irq6();alone()
 bf.verify()
 print('PASS Cue A/B and USB 5/6 coexist in DSP simulation')
