"""Reopen six-channel streams with simultaneous metering. Inspect the exact signed release."""
from test_six import *
from release import FINAL,VSB,BIN
from check_beat import TAP
def check():
    init()
    assert (FINAL/VSB).read_bytes()==m.vsb and (FINAL/BIN).read_bytes()==m.target
    s=session6()
    c,p=s.cpu,s.pipe
    low=[0x20006000]
    def observe(cpu,*_):
        low[0]=min(low[0],cpu.reg_read(m.UC_ARM_REG_SP))
    watch=c.hook_add(m.UC_HOOK_CODE,observe)
    def play(on):
        assert p.transfer(m.request(1,11,int(on),2))==b''
        assert p.transfer(m.request(0x81,10,index=2,length=1))==bytes([on])
    def controls(keys):
        m.buttons(s,keys)
        p.service(m.entries['duplex_service']&~1)
    for i in range(8):
        if i%2:play(True)
        seed=s.start()
        if not i%2:play(True)
        s.ack(seed,2);s.ack(seed,3)
        if not i:
            m.choose(s,m.A);m.choose(s,m.B)
        s.level(8192)
        controls(TAP);controls(TAP|(m.A if i%2==0 else m.B))
        assert m.read(c,0x20003200,1)==bytes([1+i%2])
        c.mem_write(m.RATE_REQUEST-1,b'\1')
        frame=[12001+i,-32768,32767,-16585,-32768+i*100,32767-i*500]
        received=bytearray()
        expected=bytearray()
        for tick in range(120):
            if tick in (0,1,12,24,36):
                packet(p,[frame]*48)
            pcm=pack('<16i',*((0x1000000+tick*256,-0x1000000,0x2200000,0x3300000)*4))
            c.mem_write(m.INPUT,pcm)
            expected.extend(bytes(24) if m.word(c,m.CAPTURE_WAIT) else m.stereo(pcm))
            p.service(m.LOCAL_GUARD)
            data=m.read_dma_packet(p)
            if data is not None:received.extend(data)
            for j in range(4):
                x=unpack('<4I',m.read(c,m.OUTPUT+16*j,16))
                assert tuple(w&~255 for w in x)==carrier(j,frame if 1<=tick<=60 else [0]*6),(i,tick,j,x)
        assert len(received)>=9*288 and any(received) and received==expected[:len(received)]
        assert m.word(c,0x20003204)==120
        controls(0); assert m.read(c,0x20003200,1)==bytes(1)
        assert m.word(c,0x20003220)==0
        play(False)
        p.service(m.LOCAL_GUARD)
        s.clock(4);s.stream(False)
        assert s.clock(64)==m.command(seed,8192,126)+m.POLL
        s.ack(seed,10)
        for _ in range(4):p.service(m.LOCAL_GUARD)
        assert s.clock(64)==m.command(seed,8192,127)+m.POLL
        s.ack(seed,26);s.ack(seed,32)
        assert s.clock(64)==b'' and m.word(c,m.CONTEXT)==0
        s.level(6001)
        if not i:c.hook_del(watch)
        print('PASS session',i,len(received),'bytes, meter, underflow to zero, stop')
    assert low[0]>=FLOOR and m.read(c,base.SUPERVISED_BASE,len(m.stage))==m.stage[:-276]+six(m.stock)+b'\0'
    print('PASS six reopen x8, first iteration SP',hex(low[0]))
if __name__=='__main__':check()
