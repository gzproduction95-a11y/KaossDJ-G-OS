"""Blackfin return words -> modeled SSI wiring -> unmodified MCU DMA interrupt -> meter and USB."""
from test_six import *
from check_beat import TAP
from release import FINAL,VSB,BIN
def check():
    init()
    assert (FINAL/VSB).read_bytes()==m.vsb and (FINAL/BIN).read_bytes()==m.target
    for k in (m.A,m.B):
        rows=render(transmit(-1,0),fx=True,raw=m.target,meter=k==m.A)
        s=ready(0)
        c,p=s.cpu,s.pipe
        api,getter=0x01000600,0x01000700
        c.mem_write(0x01000054,pack('<I',api))
        c.mem_write(api+0x40,pack('<I',getter|1));c.mem_write(getter,b'\x70\x47')
        def mode(cpu,*_):cpu.reg_write(m.UC_ARM_REG_R0,0 if cpu.reg_read(m.UC_ARM_REG_R0)==channel else 3)
        c.hook_add(m.UC_HOOK_CODE,mode,begin=getter,end=getter)
        m.buttons(s,TAP);m.buttons(s,TAP|k)
        p.service(m.entries['duplex_service']&~1)
        env=0;received=bytearray();expected=bytearray()
        for tick in range(48):
            n=68+tick%12
            row=rows[n]
            channel,rx2,rx0,_,_=m.irq.DMA_BANKS[tick%2]
            a=[x>>8 for x in row[32:48:2]]
            b=[x>>8 for x in row[16:32:2]]
            c.mem_write(m.irq.STATE+rx2,m.irq.ssi_words(a))
            c.mem_write(m.irq.STATE+rx0,m.irq.ssi_words(b))
            expected.extend(bytes(24) if m.word(c,m.CAPTURE_WAIT) else b''.join((x&0xffffff).to_bytes(3,'little') for x in a))
            p.service(m.irq.ISR)
            pkt=m.read_dma_packet(p)
            if pkt:received.extend(pkt)
            magnitude=(620000+n*4*99 if k==m.A else 130000+n*4*88)>>15
            env+=magnitude-(env>>6)
            assert m.word(c,0x20003208)==env,(k,tick,m.word(c,0x20003208),env,a,b)
        assert received and any(received) and received==expected[:len(received)]
        print('PASS relay', 'A' if k==m.A else 'B', '48 blocks, envelope and USB bytes',len(received))
if __name__=='__main__':check()
