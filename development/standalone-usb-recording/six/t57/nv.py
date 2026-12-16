"""Run the real linked ARM code with a replaceable EEPROM register model. No USB device."""
from build57 import *
from t5.storage.regression import inherited
from raw_panel import PanelDesk,report,mask,A_KEYS,B_KEYS,m
from struct import pack,unpack_from
from zlib import crc32
import check_master_usb_session as us
from unicorn import UC_HOOK_MEM_WRITE,UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_SP
from copy import deepcopy
EEP=0x400af000
SYS=0x400fe000
A=0x20005a58
P=0x200049bc
defaults=bytes([52,34,14,1,75,42,63,48]+[0]*8)
def empty():return {28:[0xffffffff]*16,30:[0xffffffff]*16}
def table(value):return bytes([value]*16)
def record(g,t):
    data=b'KGZ2'+t+pack('<I',g)
    return list(unpack_from('<7I',data+pack('<I',crc32(data))))+[0xffffffff]*9
def read(c,a):return unpack_from('<I',c.mem_read(a,4))[0]
class Model:
    def __init__(self,n=4,banks=None,did=0x18050102,used=0,retry=0,sz=0x200200,busy=0,host=True):
        self.banks=banks if banks is not None else empty()
        self.writes=[]; self.ctrl=[]; self.pending=None; self.busy=busy;self.fail=False
        self.low=0x20006000
        orig=us.stage_peripherals
        def attach(cpu,*args,**kwargs):
            result=orig(cpu,*args,**kwargs)
            self.c=cpu
            for off,val in ((0,did),(0x658,used),(0xa58,1)):cpu.mem_write(SYS+off,pack('<I',val))
            self.bank=self.index=0
            def r(c,i,w,u):
                assert w==4
                if i==0:return sz
                if i==4:return self.bank
                if i==8:return self.index
                if i==16:
                    assert not self.pending
                    return self.banks[self.bank][self.index]
                if i==24:
                    if self.busy:self.busy-=1;return 1
                    if self.pending:
                        bank,j,data=self.pending
                        self.banks[bank][j]=data^int(self.fail)
                        self.pending=None
                    return 0
                if i==28:return retry
                raise AssertionError(i)
            def w(c,i,size,val,u):
                assert size==4 and not self.pending
                if i==4:assert val in self.banks;self.bank=val
                elif i==8:assert val<16;self.index=val
                elif i==16:
                    assert did==0x18050102 and self.index<=6 and self.ctrl==[(0x658,1),(0x558,1),(0x558,0)],self.ctrl
                    self.pending=(self.bank,self.index,val)
                    self.writes.append(self.pending)
                    self.busy=1
                else:raise AssertionError(i)
            cpu.mmio_map(EEP,0x1000,r,None,w,None)
            def reg(c,k,addr,size,val,u):
                if addr in (SYS+0x558,SYS+0x658):self.ctrl.append((addr-SYS,val))
            cpu.hook_add(UC_HOOK_MEM_WRITE,reg,begin=SYS+0x558,end=SYS+0x658)
            def low(c,*a):self.low=min(self.low,c.reg_read(UC_ARM_REG_SP))
            cpu.hook_add(UC_HOOK_CODE,low,begin=A+40,end=A+700)
            return result
        init=us.Session.__init__
        def boot(*a,**kw):
            kw['host']=host
            return init(*a,**kw)
        with patch.object(us,'stage_peripherals',attach),patch.object(us.Session,'__init__',boot):
            self.d=PanelDesk(n)
        self.d.clear()
        report(self.d)
        assert self.low>=0x20005d80,hex(self.low)
        if not host:return
        assert self.get(19)[20]==0x57
        assert self.get(35)==bytes(self.c.mem_read(A,40))
    def get(self,k):return self.d.p.transfer(m.request(0xc0,0xe7,k,0x3400,40))
    def slots(self):return bytes(self.c.mem_read(P+4,16))
    def state(self):return self.c.mem_read(A+28,1)[0]
    def tick(self,k=1):
        for _ in range(k): self.d.run(0xeb44)
    def update(self,i,n):
        assert self.get(0xa000|i<<8|n)[4+i]==n
    def change(self,t):
        for i,n in enumerate(t):self.update(i,n)
    def check(self,t):
        assert self.state()==1 and self.slots()==t and self.get(35)[4:20]==t,(self.state(),self.slots(),self.writes)
        assert not self.pending
def legacy(g,t):
    data=b'KGZ1'+t[:14]+pack('<H',g)
    return list(unpack_from('<6I',data+pack('<I',crc32(data))))+[0xffffffff]*10
def exercise():
    for g in (12,65535):
        t=bytes(range(1,15))+bytes(2)
        d=Model(banks={28:legacy(g-1,table(7)),30:legacy(g,t)})
        d.check(t);d.tick(15);assert not d.writes
        d.update(15,42);d.tick(30);d.check(t[:15]+bytes([42]))
        assert d.banks[30]==legacy(g,t)
        Model(banks=d.banks).check(t[:15]+bytes([42]))
        d.banks[28][6]^=1
        Model(banks=d.banks).check(t)
    print('PASS KGZ1 latest valid mapping -> KGZ2 lazy save and broken save fallback, including wrap')
    for n in (4,6):
        d=Model(n)
        assert d.slots()==defaults and d.state()==5,(d.slots(),d.state(),d.ctrl)
        d.tick(8);assert not d.writes
        d.change(table(22));d.tick(30);d.check(table(22))
        assert d.banks[28]==record(1,table(22)),d.banks
        assert not d.d.wire
        count=len(d.writes)
        d.change(table(22));d.tick(35);assert len(d.writes)==count
        d=Model(n,d.banks);d.check(table(22))
        d.d.program(45);d.d.time(100)
        report(d.d,mask(A_KEYS,'Mode')|mask(A_KEYS,'Play'))
        d.d.time(2601);d.tick(1);report(d.d)
        d.tick(28)
        expected=bytearray(table(22));expected[8]=45
        d.check(expected)
        d=Model(n,d.banks);d.check(expected)
        d.d.program(86);d.d.time(3500)
        report(d.d,mask(B_KEYS,"Mode"));report(d.d,mask(B_KEYS,'Mode'),wheels=(0,166))
        d.d.time(6000);d.tick();report(d.d);d.tick(28)
        expected[5]=86
        d.check(expected)
        d=Model(n,d.banks);d.check(expected)
        print('PASS cold boot, all slots, no duplicate, physical Play + jog, reset',n,hex(d.low),d.d.finish())
    for options,state in [({'did':0x18050101},0),({'did':0},0),({'used':1},4),({'retry':4},3),({'retry':8},3),({'sz':0},3)]:
        d=Model(**options)
        d.change(table(5));d.tick(12)
        assert d.state()==state and not d.writes and d.slots()==table(5)
        if state==0:assert not d.ctrl
    for i in (0,3,15):
        b=empty();b[28][i]=85;b[30]=record(9,table(25));d=Model(banks=b)
        assert d.state()==4 and d.slots()==table(25)
        d.update(4,18);d.tick(30);assert not d.writes
    print('PASS B1/unknown disabled, prior owner, nonblank, geometry, retry errors')
    d=Model();d.fail=True;d.update(2,86);d.tick(15)
    assert d.state()==3 and len(d.writes)==1
    d=Model();d.busy=400;d.update(6,56);d.tick(265)
    assert d.state()==3 and not d.writes
    b={28:record(65535,table(10)),30:record(0,table(11))}
    d=Model(banks=deepcopy(b));d.check(table(11))
    d.change(table(20));d.tick(6);d.change(table(21));d.tick(50);d.check(table(21))
    assert d.banks[30]==record(2,table(21))
    print('PASS readback failure, timeout, sequence wrap, update during save')
    for i in range(7):
        broken=deepcopy(b);broken[30][i]^=1
        d=Model(banks=broken)
        assert d.slots()==table(10)
    print('PASS invalid tag / CRC rollback in each word')
    d=Model(banks=deepcopy(b));d.change(table(37))
    cases=0
    for _ in range(30):
        d.tick()
        if d.pending:
            bank,j,new=d.pending
            for value in (d.banks[bank][j],new,(new^0x4020)):
                trial=deepcopy(d.banks);trial[bank][j]=value
                r=Model(banks=trial)
                assert r.slots()==(table(37) if j==6 and new==value else table(11)),(r.slots(),j,value)
                cases+=1
            d.tick()
    assert cases==18,cases
    print('PASS simulated word interruption before, after, torn',cases)
if __name__=='__main__':
    with base.isolated():
        _,c=base.candidate()
        print(c.hashes)
        with inherited(c):exercise()
