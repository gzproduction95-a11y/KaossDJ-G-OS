from build import *
from check_duplex_mcu import (Session,AUTO_DELAY,request,LOCAL_GUARD,GAIN,INPUT,OUTPUT,RATE_REQUEST,
                             CAPTURE_WAIT,word,read,playback_packet,read_dma_packet,stereo,UC_HOOK_CODE,
                             UC_ARM_REG_R0,UC_ARM_REG_R1,DISPLAY,GUARD_BASE,CONTEXT,POLL,command,
                             StartupPipe,start_usb,stage_peripherals,controller_packets,prepare_capture,
                             USB_RESET,power_only,SUPERVISED_BASE,unpack_from_config,UC_ARM_REG_SP)
from struct import unpack
from check_recording import return_from_boundary
from check_master import CONTROL_ACTIVE
from unittest.mock import patch
import check_duplex_capture_irq as irq
from unicorn.arm_const import UC_ARM_REG_PC
from random import Random
stock=STOCK.read_bytes()[256:]
MODE=1<<8
A=1<<4
B=1<<25
def buttons(s,mask):
    for n in (0,1):
        s.cpu.reg_write(UC_ARM_REG_R0,(mask>>(16*n))&65535)
        s.cpu.reg_write(UC_ARM_REG_R1,n)
        s.pipe.service(0x9fc6)
def choose(s,deck,usb=True,reverse=False):
    for mask in (MODE,MODE|deck,MODE|deck,deck if reverse else MODE,0):
        buttons(s,mask)
    label=read(s.cpu,word(s.cpu,DISPLAY),4)
    assert label==bytes((0,0x3e if usb else 0x48,0x40,0x6f if deck==A else 0x7c)),label
def session():
    return Session(stock,vsb[256:],boot,stage,delay=AUTO_DELAY,external_image=target,configuration=four(stock))
def ui():
    s=session()
    c=s.cpu
    ev=[];tx=[]
    def record(c,*a):ev.append(c.reg_read(UC_ARM_REG_R0))
    def midi(c,*a):
        tx.append(read(c,c.reg_read(UC_ARM_REG_R0),c.reg_read(UC_ARM_REG_R1)))
        return_from_boundary(c,*a)
    for address,cb in ((0xea60,record),(0xc7a2,midi),(0xb50c,return_from_boundary)):
        c.hook_add(UC_HOOK_CODE,cb,begin=address,end=address)
    def task():s.pipe.service(entries['duplex_service']&~1)
    def dispatch():s.pipe.service(0x76d0)
    c.mem_write(CONTROL_ACTIVE,bytes(1))
    task()
    assert not ev
    s.pipe.service(0x7a84)
    assert read(c,CONTROL_ACTIVE,1)==b'\1'
    print('initial panel',tx)
    tx.clear()
    task();dispatch();task();dispatch()
    print('Boot FX',ev,tx,read(c,0x20001be1,3).hex(),read(c,0x20001bc4,3).hex())
    assert tx[:3]==[bytes.fromhex(x) for x in ("c600","b66e64","b6122e3270")] and tx[3:]==[b'\xb7\x57\x7f',b'\xb8\x57\x7f']
    def leds():
        return (read(c,0x20001be1,1)[0]&1,read(c,0x20001bc6,1)[0]>>7)
    assert leds()==(1,1)
    for key,expected in ((6,(0,1)),(31,(0,0)),(31,(0,1)),(6,(1,1))):
        buttons(s,1<<key);dispatch();buttons(s,0);dispatch();task()
        assert leds()==expected,(key,leds(),tx)
    ev.clear()
    for deck in (A,B):
        choose(s,deck)
        choose(s,deck,False,True)
    assert not ev,ev
    buttons(s,MODE);buttons(s,0)
    assert ev==[0x7f001b00,0x1b00]
    ev.clear()
    for key in (A,B):buttons(s,key);buttons(s,0)
    assert ev==[0x7f002b00,0x2b00,0x7f005a00,0x5a00],ev
    ev.clear()
    for keys in (A,A|MODE,MODE,0):buttons(s,keys)
    assert ev==[0x7f002b00,0x2b00,0x7f001b00,0x1b00],ev
    for active in (0,1):
        c.mem_write(0x20004a40,pack('<I',active))
        c.mem_write(0x20000e70,bytes([active]))
        ev.clear()
        for keys in (MODE,MODE|A,MODE,0):buttons(s,keys)
        assert ev==[0x7f001b00,0x7f002b00,0x2b00,0x1b00],ev
    print('PASS missing-stage and Controller event passthrough')
    print('PASS stock FX button and LED buffers, independent toggles, single Mode/A/B, four chords')
def audio(mask):
    s=session()
    c,p=s.cpu,s.pipe
    seed=s.start();s.ack(seed,2);s.ack(seed,3)
    assert p.transfer(request(1,11,1,2))==b''
    for bit,key in [(1,A),(2,B)]:
        if mask&bit:choose(s,key)
    c.mem_write(GAIN+2,pack('<hh',8192,4096))
    c.mem_write(RATE_REQUEST-1,b'\1')
    expected=bytearray();received=bytearray()
    rng=Random(214)
    out=[]
    for tick in range(12*48):
        if tick%12==0 or tick==1:
            count=(49,48,47)[(tick//12)%3]
            if tick==1:count=48
            data=[(rng.randint(-400000,400000),rng.randint(-400000,400000),
                   rng.randint(-400000,400000)*2,rng.randint(-400000,400000)*2) for _ in range(count)]
            out.extend(data)
            playback_packet(p,sum(data,()))
        pcm=pack('<16i',*((0x11000000+tick*256,-0x10000000,0xe000000,0xa000000)*4))
        expected.extend(bytes(24) if word(c,CAPTURE_WAIT) else stereo(pcm))
        c.mem_write(INPUT,pcm)
        p.service(LOCAL_GUARD)
        packet=read_dma_packet(p)
        if packet is not None:received.extend(packet)
        if tick:
            words=unpack('<16i',read(c,OUTPUT,64))
            for k in range(4):
                a,b,d,e=out[4*(tick-1)+k]
                if mask&1:
                    assert words[4*k:4*k+2]==((a<<8&~1023)|(k<<8),(b<<8&~1023)|((3-k)<<8)),(tick,mask,words,(a,b))
                else:assert words[4*k]&~0xffff==0x200000
                assert words[4*k+2:4*k+4]==((d<<7,e<<7) if mask&2 else (0x7000000,0x5000000)),(tick,words,d,e)
    assert len(received)>=288*47 and any(received) and received==expected[:len(received)]
    print('PASS analog/USB mask',mask,'4 independent channel sequence, B gain 1/2, capture bytes',len(received))
def regress():
    def feed(pipe,samples):playback_packet(pipe,sum(((a,b,123456,-432101) for a,b in zip(samples[::2],samples[1::2])),()))
    with patch.object(irq,'duplex_configuration',four):
        for duplex,first in [(True,False),(True,True),(False,False)]:
            irq.run(vsb,target,stage,boot,feed,duplex=duplex,playback_first=first)
    s=session()
    c,p=s.cpu,s.pipe
    s.clock()
    pos=len(s.link.wire)
    for i in range(-1,25):
        c.mem_write(0x20004364,pack('<I',20+round(max(i,0)*250/3)))
        c.reg_write(UC_ARM_REG_R1,0xfa if i<0 else 0xf8)
        p.service(GUARD_BASE+0x10);p.service(entries['duplex_service']&~1)
    sent=bytes(s.link.wire[pos:])
    assert b'\xb6\x12\x2e\x32\x70' in sent and b'\xb6\x78\x51' in sent and b'\xb6\x78\x00' in sent,sent
    print('PASS R10.3 MIDI sync and phase')
    ctrl=StartupPipe(vsb[256:],boot=boot)
    start_usb(ctrl,controller=True,expected=True,setup_peripherals=lambda c:stage_peripherals(c,boot,target,[],usb_startup=True))
    ctrl.interrupt(bus_status=USB_RESET)
    cfg=unpack_from_config(stock)
    assert ctrl.transfer(request(0x80,6,0x200,length=len(cfg)))==cfg
    assert word(ctrl.cpu,0x20004a40)==0
    pairs=[prepare_capture(stock,app,controller=True,boot=boot) for app in (stock,vsb[256:])]
    assert controller_packets(pairs[0])==controller_packets(pairs[1])
    power_only(stock,boot,vsb[256:],target,stage,stage_base=SUPERVISED_BASE)
    print('PASS Controller profile and packets')
if __name__=='__main__':
    vsb,target,stage,boot,entries=build()
    print('TEST',sha256(vsb).hexdigest(),sha256(target).hexdigest())
    ui()
    for mask in range(4):audio(mask)
    regress()
