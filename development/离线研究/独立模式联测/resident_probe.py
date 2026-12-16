"""RAM-only Unicorn experiment. No device I/O or firmware image output."""
from random import Random
from struct import pack
from hashlib import sha256
from stereo_probe import (TAIL,adapter,ROOT,RELEASE_BIN,RELEASE_VSB,read_boot,
    run_pause,read,Session,STAGE_SECTOR,RECORD_QUEUE,playback_packet)
from pack_bench import WORK,SLOTS,compile_test,UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2
from aux_wire import send,match
from stream_join import Join
from aux_receive import receive
from check_master_usb_session import command,CONTEXT,POLL,LOCAL_GUARD
from check_duplex_capture_irq import STOCK,AUTO_DELAY,duplex_configuration,request,word
from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC

META=WORK+2024
WIRE=(784,1152,1388)
def resident():
    code=compile_test(4,TAIL+960,shared=True)
    assert len(code)<=960 and TAIL%4==0
    table=bytearray()
    for x in range(16):
        for _ in range(4):
            x=(x>>1)^(0xedb88320 if x&1 else 0)
        table+=pack('<I',x)
    print('RAM',hex(TAIL),'code',len(code),'table',len(table),'unused',960-len(code))
    return code.ljust(960,b'\xa5')+bytes(table)

def interface(s,on):
    assert s.pipe.transfer(request(1,11,int(on),2))==b''
    assert s.pipe.transfer(request(0x81,10,index=2,length=1))==bytes([on])

def call(s,pc,*args):
    for reg,value in zip((UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2),args):
        s.cpu.reg_write(reg,value)
    s.pipe.service(pc)
    return s.cpu.reg_read(UC_ARM_REG_R0)

def writer(c):
    return int.from_bytes(read(c,0x2000040a,2),'little')

def can_accept(c):
    # Desktop admission check only. A physical USB isochronous packet cannot wait.
    i=writer(c)
    consumer=int.from_bytes(read(c,0x20000406,2),'little')
    assert i<3 and consumer<3
    return (i+1)%3!=consumer and not read(c,META+i,1)[0]

def preserved(c):
    return read(c,WORK,16)+read(c,WORK+1020,132)+read(c,WORK+2047,1)

class Stream:
    def __init__(self,s,image):
        self.s=s
        self.image=image
        self.rng=Random(106)
        self.seq=0
        self.join=Join()
        self.deck_left=self.hp_left=b''
        cpu=s.cpu
        assert word(cpu,WORK)==0x44555032
        cpu.mem_write(META,bytes(23))
        self.conflicts=[]
        def guard(c,access,a,n,v,u):
            if a<WORK+16 or WORK+1020<=a<WORK+1152:return
            pc=c.reg_read(UC_ARM_REG_PC)
            if not TAIL<=pc<TAIL+960:self.conflicts.append((hex(pc),hex(a)))
        self.watch=cpu.hook_add(UC_HOOK_MEM_WRITE,guard,begin=WORK,end=WORK+2047)
    def block(self,via_out=True,*,variable=False):
        s=self.s
        c=s.cpu
        seq=self.seq
        nd,nh=((49,48),(47,49),(48,47))[seq%3] if variable else (48,48)
        deck=self.rng.randbytes(nd*12)
        phones=self.rng.randbytes(nh*4)
        d=self.deck_left+deck
        h=self.hp_left+phones
        data=b''.join(d[i*12:i*12+12]+h[i*4:i*4+4] for i in range(48))
        self.deck_left,self.hp_left=d[576:],h[192:]
        assert len(data)==768
        ctrl=self.rng.randbytes(seq%9)
        # Feed the stock OUT IRQ with a synthetic packet. No descriptor changes.
        if via_out:
            assert can_accept(c)
            playback_packet(s.pipe,[int.from_bytes(deck[i:i+3],'little') for i in range(0,len(deck),3)])
            assert call(s,0xcec4,1)==1
            ptr=call(s,0xcef2,0)
            assert call(s,0xcee6)==nd*12 and read(c,ptr,nd*12)==deck
            slot=(ptr-SLOTS)//588
            assert slot in range(3) and ptr==SLOTS+588*slot
        else:
            slot=seq%3
            c.mem_write(SLOTS+588*slot,deck)
        if seq==0:c.mem_write(META+3,bytes([slot]))
        assert not read(c,META+slot,1)[0]
        c.mem_write(META+slot,bytes([nd]))
        cursor,held=read(c,META+7,2)
        assert held+nh<=100
        for i in range(nh):
            c.mem_write(WORK+1624+4*((cursor+held+i)%100),phones[4*i:4*i+4])
        c.mem_write(META+8,bytes([nh+held]))
        c.mem_write(META+10,ctrl.ljust(8,b'\0')+bytes([len(ctrl)]))
        saved=preserved(c)
        dest=read(c,META+5,1)[0]
        assert read(c,TAIL,1024)==self.image
        assert call(s,TAIL,WORK,SLOTS,seq)==0
        assert preserved(c)==saved
        assert read(c,META+8,1)[0]*4==len(self.hp_left)
        assert (sum(read(c,META,3))-read(c,META+4,1)[0])*12==len(self.deck_left)
        lane=(read(c,WORK+16,768)*2)[dest*12:dest*12+576]
        wire=read(c,WORK+WIRE[seq%3],235)
        assert (lane,wire)==send(seq,data,ctrl)
        assert match(seq,lane,wire)==(data,ctrl)
        if seq%2==0:self.join.uart(wire)
        for start in range(0,576,48):self.join.ssi(lane[start:start+48])
        if seq%2:self.join.uart(wire)
        if seq==0:assert not self.join.out
        elif seq==1:
            assert self.join.out[-1]==(seq,data,b'')
            assert self.join.confirm_state(self.join.epoch)
        else:assert self.join.out[-1]==(seq,data,ctrl)
        assert read(c,META+22,1)[0]==(seq+1)*48%256
        if via_out:
            call(s,0xcf08)
            assert call(s,0xcec4,1)==0
        # Host-side test sink releases the two completed banks immediately.
        c.mem_write(META+6,bytes(1))
        c.mem_write(META+19+seq%3,bytes(1))
        self.seq+=1
        assert not self.conflicts,self.conflicts[:3]
    def finish(self):
        self.s.cpu.hook_del(self.watch)
        assert not self.conflicts,self.conflicts[:3]

def pauses(app,spi,boot,image):
    for miss in range(6):
        baseline=run_pause(app,spi,boot,128,miss,lambda c:None)
        def install(c):
            nonlocal verify
            verify=adapter(c,image)
        def step(s,ms):
            nonlocal stream
            if not ms:
                interface(s,True)
                stream=Stream(s,image)
            stream.block(variable=bool(miss%2))
        stream=verify=None
        got=run_pause(app,spi,boot,128,miss,install,between=step)
        verify()
        stream.finish()
        assert got==baseline
        print('PASS interleaved ms',stream.seq,'variable',bool(miss%2),'skip',miss,'peak',got[0],'first divergence',got[1],'bytes equal',len(got[2]))

def lifecycle(app,spi,boot,image):
    stage=spi[STAGE_SECTOR:STAGE_SECTOR+3440]
    stock=STOCK.read_bytes()[256:]
    s=Session(stock,app[256:],boot,stage,delay=AUTO_DELAY,external_image=spi,configuration=duplex_configuration(stock))
    c=s.cpu
    verify=adapter(c,image)
    last=None
    for turn in range(12):
        first=turn%3
        if first==1:interface(s,True)
        seed=s.start()
        assert last!=seed
        last=seed
        if first==2:interface(s,True)
        s.ack(seed,2)
        s.ack(seed,3)
        stream=Stream(s,image)
        if turn==1:
            decoded=[]
            def check_blackfin(seq,lane,wire):
                out,cycles=receive(seq,lane,wire)
                assert out==match(seq,lane,wire) and out
                decoded.append(cycles)
                return out
            stream.join.decode=check_blackfin
        for i in range(9):
            stream.block(via_out=bool(first),variable=True)
            s.pipe.service(LOCAL_GUARD)
        assert not stream.deck_left and not stream.hp_left
        if turn==1:
            assert len(decoded)==9
            print('PASS resident -> stream align -> Blackfin unpack, 9 packets, cycles',min(decoded),max(decoded))
        if first:interface(s,False)
        assert s.clock(4)==b''
        s.stream(False)
        assert s.clock(64)==command(seed,6001,126)+POLL
        s.ack(seed,10)
        for _ in range(4):s.pipe.service(LOCAL_GUARD)
        assert s.clock(64)==command(seed,6001,127)+POLL
        s.ack(seed,26)
        s.ack(seed,32)
        assert s.clock(64)==b'' and word(c,CONTEXT)==0
        stream.finish()
        verify(traffic=False)
        s.level(6001)
    print('PASS 12 open/stop sessions, 4 per order, 108 variable packet blocks, one RAM load')
    call(s,0x812e,RECORD_QUEUE,64)
    assert read(c,TAIL,1024)==bytes(1024)
    print('CONTROL full audio ring clear wipes 1024/1024 address range, reload required')

def check():
    folder=ROOT/'固件交付/KDP8-R10.3'
    app=(folder/RELEASE_VSB).read_bytes()
    spi=(folder/RELEASE_BIN).read_bytes()
    assert sha256(app).hexdigest()=='0b99a7ea7f8657624edcb316bab9d6f408e1c3ab02b5916800f02c569edd4a42'
    assert sha256(spi).hexdigest()=='c7c1d93ccba8db04cba619cb272d9eb63c78a6bca2b77cb3157f382019331b4a'
    boot=read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')
    image=resident()
    pauses(app,spi,boot,image)
    lifecycle(app,spi,boot,image)
if __name__=='__main__':check()
