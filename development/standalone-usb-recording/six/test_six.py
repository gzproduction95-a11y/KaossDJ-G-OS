from candidate import *
import check as m
import check_master_usb_session as us
from render import frames,carrier,buses,render
from check_ssi_tx_tag import decode
from struct import unpack
from functools import lru_cache

def init():
 m.vsb,m.target,m.stage,m.boot,m.entries=build6()
 print(sha256(m.vsb).hexdigest(),sha256(m.target).hexdigest())
def session6():
 original=us.stage_peripherals
 def power(cpu,*a,**k):
    result=original(cpu,*a,**k)
    cpu.mem_write(0x20001ba8,pack('<I',1<<29))
    return result
 cfg=six(m.stock)
 with patch.object(us,'stage_peripherals',power):
    return m.Session(m.stock,m.vsb[256:],m.boot,m.stage[:-276]+cfg+b'\0',delay=m.AUTO_DELAY,external_image=m.target,configuration=cfg)
def packet(p,fs):
 data=b''.join(pack('<6h',*f) for f in fs)
 m.playback_packet(p,tuple(int.from_bytes(data[j:j+3],'little') for j in range(0,len(data),3)))
def ready(mask):
 s=session6()
 p,c=s.pipe,s.cpu
 seed=s.start();s.ack(seed,2);s.ack(seed,3)
 assert p.transfer(m.request(1,11,1,2))==b''
 if mask&1:m.choose(s,m.A)
 if mask&2:m.choose(s,m.B)
 c.mem_write(m.GAIN+2,pack('<hh',8192,8192))
 c.mem_write(m.RATE_REQUEST-1,b'\1')
 return s
@lru_cache(None)
def transmit(mute=-1,mask=3,measuring=0):
    s=ready(mask)
    p,c=s.pipe,s.cpu
    if measuring:
        m.buttons(s,1<<29)
        m.buttons(s,(1<<29)|measuring)
        p.service(m.entries['duplex_service']&~1)
        assert m.read(c,0x20003200,1)==bytes([1 if measuring==m.A else 2])
    api,getter=0x01000600,0x01000700
    c.mem_write(0x01000054,pack('<I',api))
    c.mem_write(api+0x40,pack('<I',getter|1));c.mem_write(getter,b'\x70\x47')
    def mode(cpu,*_):cpu.reg_write(m.UC_ARM_REG_R0,0 if cpu.reg_read(m.UC_ARM_REG_R0)==channel else 3)
    c.hook_add(m.UC_HOOK_CODE,mode,begin=getter,end=getter)
    fs=frames(mute)*2
    sent=[];idx=0
    for tick in range(50):
        if tick in (0,1,12,24,36,48):
            n=(47,49,48)[(tick//12+(tick!=0))%3]
            packet(p,fs[idx:idx+n]);idx+=n
        channel,rx2,rx0,tx0,tx2=m.irq.DMA_BANKS[tick%2]
        for offset in [rx2,rx0]:c.mem_write(m.irq.STATE+offset,m.irq.ssi_words([987654,-987654]*4))
        p.service(m.irq.ISR)
        if tick<2:continue
        a,b=[decode(m.read(c,m.irq.STATE+k,32)) for k in (tx0,tx2)]
        for j in range(4):
            words=a[2*j:2*j+2]+b[2*j:2*j+2]
            f=list(fs[len(sent)])
            if not mask&2:f[2:4]=[987654>>8,-987654>>8]
            expected=carrier(j,f,mask)
            actual=tuple((z>>4)<<8 for z in words)
            assert actual==expected,(tick,j,mask,tuple(map(hex,actual)),tuple(map(hex,expected)),f)
            sent.append(actual)
    if measuring:
        assert m.word(c,0x20003204)==50
        assert m.word(c,0x20003208)>0
    return sent
def verify():
 for mask in (3,2,1,0):
    sent=transmit(-1,mask)
    full=buses(render(sent,raw=m.target))
    assert all(any(x) for x in full)
    print('PASS USB and SSI, mask',mask)
    for ch in range(6):
        row=buses(render(transmit(ch,mask),raw=m.target))
        assert [i for i in (0,2,3) if row[i]!=full[i]]==([3] if ch>=4 else [0,2] if mask&(1<<(ch//2)) else []),ch
    print('PASS isolation mask',mask)
    for key in (m.A,m.B):
        assert transmit(-1,mask,key)==sent
    print('PASS SSI during Tap+A/B mask',mask)
 for fx in (False,True):
    sent=transmit()
    plain=render(sent,fx=fx,raw=m.target)
    active=render(sent,fx=fx,raw=m.target,meter=True)
    assert buses(active)==buses(plain)
    for n,r in enumerate(active):
        for j in range(4):
            x,y=r[16+4*j:19+4*j:2]
            if 12<=n<80:
                value=((x>>8&15)<<4)|(y>>8&15)
                assert value==(620000+(4*n+j)*99)>>15,(n,j,value,x,y)
            else:assert (x,y)==plain[n][16+4*j:19+4*j:2]
    print('PASS DSP A envelope, B restoration, identical USB mix, FX',fx)
if __name__=='__main__':
 init();verify()
