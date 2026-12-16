"""Exercise the linked ARM panel handler, route commands and result packet decoder."""
from test_btt import *
from test_six import m
from check_beat import Desk,TAP
from unicorn.arm_const import UC_ARM_REG_LR
ADDR=0x20003200
def expected(x):
    tenth=(x+5)//10
    digit=tenth%10
    return 100*(tenth//10)+(100 if digit>=7 else 50 if digit>=4 else 0)
def runbuf(c,samples,kind):
    address=0x300000
    if not any(lo<=address<=hi for lo,hi,_ in c.mem_regions()):c.mem_map(address,0x200000)
    c.mem_write(address,assemble(HERE.parents[1]/'feed.S',('FIELD=0',)))
    c.mem_write(address+4096,samples)
    c.reg_write(UC_ARM_REG_LR,0x10001)
    c.reg_write(m.UC_ARM_REG_R0,len(samples)//16)
    c.emu_start(address|1,0x10000,count=150*len(samples)//16)
    assert c.reg_read(m.UC_ARM_REG_PC)==0x10000
from test_six import session6
from unittest.mock import patch

def start(build=None):
    if build is None:
        from integrated import upstream
        m.vsb,m.target,m.stage,m.boot,m.entries=upstream()
        m.vsb=mcu(m.vsb)
    else:
        m.vsb,m.target,m.stage,m.boot,m.entries=build()
    print('Panel hash',sha256(m.vsb).hexdigest(),flush=True)

def setup(source,mode=4,tap=None,lock=False,hold=None):
    with patch.object(m,'session',session6 if mode==6 else m.session):
        d=Desk()
    c=d.c;c.hook_del(d.stack)
    if lock:d.mode(1)
    if source>=2:
        c.mem_write(m.CONTEXT+4,pack('<I',3));c.mem_write(0x20004347,b'\x02')
        m.choose(d.s,m.A);m.choose(d.s,m.B)
    t=5000
    if tap:
        for j in range(4):
            step=t+round(240000*j/tap)
            d.time(step);d.keys(TAP);d.time(step+80);d.keys(0)
        t=step+(500 if hold is None else hold)
    k=m.B if source%2 else m.A
    d.wire.clear()
    d.time(t);d.keys(TAP);d.keys(TAP|k);d.service(t+40)
    cmds=[];wire=bytes(d.wire)
    for i in range(len(wire)-2):
        if wire[i:i+2]==b'\xb6\x78':cmds.append(wire[i+2])
    want=[0x52+source]
    if tap and (hold is None or hold<12288):want.insert(0,0x49+round(tap/4))
    assert cmds==want,(wire.hex(),cmds,want,m.read(c,ADDR,40).hex())
    assert m.read(c,ADDR,1)==bytes([source%2+1])
    return d,t,k,cmds

def release(d,t,k,v,lock=False):
    before=d.bpm()
    assert m.word(d.c,ADDR+32)==v,(v,m.read(d.c,ADDR,40).hex())
    d.keys(TAP if k==m.B else k);d.service(t+16100);d.keys(0);d.service(t+16150)
    assert m.word(d.c,ADDR)&255==0 and b'\xb6\x78\x56' in d.wire,(d.wire.hex(),m.read(d.c,ADDR,40))
    assert d.bpm()==(before if lock or not v else expected(v)),(before,v,d.bpm(),lock)
    return d.bpm()

def feed(d,octets):
    # One sample block per DMA callback. The DSP repeats this code on all 4 frames.
    bank=bytearray(16*len(octets))
    bank[9::16]=bytes((q>>4)|0xf0 for q in octets)
    bank[13::16]=bytes((q&15)|0xb0 for q in octets)
    runbuf(d.c,bytes(bank),False)

def test(code):
    for mode,src,tap,lock in [(4,0,None,False),(4,1,None,True),(4,2,None,False),
                              (4,3,None,False),(6,2,68,False),(6,2,72,False),(6,3,None,False)]:
        d,t,k,cmds=setup(src,mode,tap=tap,lock=lock)
        before=d.bpm()
        echo,(a,b),peak,hint=run(code,cmds,pre=0x53)
        feed(d,echo[:36000])
        assert d.bpm()==before and m.word(d.c,ADDR+32)==a,(a,d.bpm(),m.read(d.c,ADDR,40).hex())
        feed(d,echo[36000:])
        value=release(d,t,k,b,lock)
        print('PASS source',src,'channels',mode,'hint',hint,'callbacks',m.word(d.c,ADDR+4),'3s',a,'4s',b,'release',value,'MIDI lock',lock,flush=True)
    d,t,k,cmds=setup(0,4,tap=68,hold=12500)
    bogus=struct.pack('>HH',9000,9000^0xa55a)
    feed(d,bogus*8+bytes(34000)+bogus+bytes(1200))
    assert release(d,t,k,0)==6800 or abs(d.bpm()-6800)<10
    d,t,k,cmds=setup(2,6)
    echo,(a,b),peak,hint=run(code,cmds,tracks=(24,64,311,184))
    assert a==b==0
    feed(d,echo)
    release(d,t,k,0)
    print('PASS stale hints, premature packets, singleton packets, no-signal hold')
if __name__=='__main__':
    start();test(blob())
