"""Run after the final image is linked. All USB, audio, and flash devices are emulated."""
from integrated import build6
from linked import verify,region
from panel import start,test,standalone,m,ADDR,TAP,expected,runbuf
from test_six import ready
from unittest.mock import patch
from unicorn.arm_const import UC_ARM_REG_R4,UC_ARM_REG_R5
from struct import pack
from pathlib import Path
import sys

def relay(rows):
    # Model the archived SPORT/SSI wiring. Only the first 35,245 DMA
    # callbacks are fast-forwarded using the real meter on silence.
    s=ready(0)
    c,p=s.cpu,s.pipe
    api,getter=0x01000600,0x01000700
    c.mem_write(0x01000054,pack('<I',api))
    c.mem_write(api+0x40,pack('<I',getter|1));c.mem_write(getter,b'\x70\x47')
    def mode(cpu,*_):cpu.reg_write(m.UC_ARM_REG_R0,0 if cpu.reg_read(m.UC_ARM_REG_R0)==channel else 3)
    c.hook_add(m.UC_HOOK_CODE,mode,begin=getter,end=getter)
    m.buttons(s,TAP);m.buttons(s,TAP|m.A)
    p.service(m.entries['duplex_service']&~1)
    assert m.word(c,ADDR+36)==0x52
    runbuf(c,bytes(16*35245),False)
    received=bytearray();target=bytearray();latched=[]
    for tick,row in enumerate(rows):
        channel,rx2,rx0,_,_=m.irq.DMA_BANKS[tick%2]
        a=[x>>8 for x in row[32:48:2]]
        b=[x>>8 for x in row[16:32:2]]
        c.mem_write(m.irq.STATE+rx2,m.irq.ssi_words(a))
        c.mem_write(m.irq.STATE+rx0,m.irq.ssi_words(b))
        target.extend(bytes(24) if m.word(c,m.CAPTURE_WAIT) else b''.join((x&0xffffff).to_bytes(3,'little') for x in a))
        p.service(m.irq.ISR)
        pkt=m.read_dma_packet(p)
        if pkt:received.extend(pkt)
        if m.word(c,ADDR+32):
            assert m.word(c,ADDR+32)==8998
            latched.append(tick)
    assert received and any(received) and received==target[:len(received)],(len(received),len(target))
    assert latched and latched[0]==76 and latched[-1]==len(rows)-1,latched
    assert m.word(c,ADDR+4)==35245+len(rows)
    m.buttons(s,TAP);p.service(m.entries['duplex_service']&~1)
    assert int.from_bytes(m.read(c,0x20000e94,2),'little')==9000
    print('PASS DSP 89.98, SSI routing, DMA ISR, MCU accepted at block',35246+latched[0],'-> 90.00 release; USB capture bytes',len(received),'in model')

def quantize():
    s=m.session()
    c=s.cpu
    c.reg_write(UC_ARM_REG_R4,ADDR)
    c.reg_write(UC_ARM_REG_R5,ADDR-144)
    for t in range(4000,30001):
        c.mem_write(ADDR+32,pack('<I',t))
        c.emu_start(0xfa89,0x6c7a,count=40)
        assert c.reg_read(m.UC_ARM_REG_PC)==0x6c7a
        assert c.reg_read(m.UC_ARM_REG_R0)==int.from_bytes(m.read(c,0x20000e94,2),'little')==expected(t)
    print('PASS 26,001 releases at 0.01 BPM resolution')

if __name__=='__main__':
    start(build6)
    if len(sys.argv)>1:
        folder=Path(sys.argv[1])
        assert next(folder.glob('*.vsb')).read_bytes()==m.vsb
        assert next(folder.glob('*.bin')).read_bytes()==m.target
    code=region(m.target)
    rows=verify(m.target)
    relay(rows)
    quantize()
    test(code)
    standalone(code)
    print('PASS T4 BTT full offline regression')
