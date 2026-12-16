from revision import *
candidate.build6=build6
from test_snap import expected
from test_six import *
from check_beat import Desk,TAP
from math import exp,pi,sin
from unicorn.arm_const import UC_ARM_REG_LR
from random import Random
ADDR=0x20003200
def runbuf(c,samples,kind):
 # Feed actual meter entry in a single evaluator call, at 12 kHz
 address=0x300000
 if not any(lo<=address<=hi for lo,hi,_ in c.mem_regions()):c.mem_map(address,0x200000)
 code=assemble(D/'feed.S',(f'FIELD={int(kind)}',))
 c.mem_write(address,code)
 c.mem_write(address+4096,samples)
 c.reg_write(UC_ARM_REG_LR,0x10001)
 c.reg_write(m.UC_ARM_REG_R0,len(samples)//16)
 c.emu_start(address|1,0x10000,count=150*len(samples)//16)
 assert c.reg_read(m.UC_ARM_REG_PC)==0x10000
def buf(a,b,kind,seconds=5):
 out=bytearray()
 noise=Random(411)
 for n in range(seconds*12000):
    def value(bpm):
        if not bpm:return 0
        if bpm==-1:return 12000
        if bpm==-2:return round(10000*sin(2*pi*440*n/12000))
        if bpm==-3:return noise.randrange(-7500,7500)
        if bpm==-4:return round(18000*exp(-n/800))
        t=(n/12000)%(60/bpm)
        return round(14000*exp(-t*26)*sin(2*pi*70*t))
    x,y=value(a),value(b)
    if kind==0:out.extend(pack('<4i',x<<16,-x<<16,y<<16,-y<<16))
    if kind==1:
        v=abs(x)>>7
        out.extend(pack('<4i',y<<16,y<<16,(y<<16)|((v>>4)<<8),(-y<<16)|((v&15)<<8)))
    if kind==2:out.extend(pack('<8h',x,-x,y,-y,31000,-30000,0,0))
    if kind==3:out.extend(b''.join(((k<<8)&0xffffff).to_bytes(3,'little') for k in (x,-x,y,-y))+bytes(4))
 return bytes(out)
def case(kind,key,first=0,a=90,b=140,locked=False):
 with patch.object(m,'session',session6 if kind==2 else m.session):
    d=Desk()
 c=d.c
 c.hook_del(d.stack)
 if locked:d.mode(1)
 c.mem_write(0x20000e94,pack("<H",11700))
 if kind:
    c.mem_write(m.CONTEXT+4,pack('<I',3))
    if kind>=2:
        c.mem_write(0x20004347,b'\x02')
        m.choose(d.s,m.A);m.choose(d.s,m.B)
 d.keys(TAP);d.keys(TAP|key)
 d.service(500)
 assert m.read(c,ADDR,1)==bytes([1 if key==m.A else 2]),m.read(c,ADDR,8)
 runbuf(c,buf(a,b,kind),kind>=2)
 assert d.bpm()==11700
 v=m.word(c,ADDR+32)
 d.keys(TAP if first else key);d.service(21500);d.keys(0);d.service(21600)
 assert m.word(c,ADDR)&255==0
 target=a if key==m.A else b
 wire=bytes(d.wire)
 for cmd in (b'\xb6\x78\x52',b'\xb6\x78\x53'):
    assert (cmd in wire)==(key==m.A),(wire.hex(),key)
 if target>0:assert abs(v-target*100)<=60,(target,v)
 else:assert v==0,(target,v)
 assert d.bpm()==(expected(v) if v and not locked else 11700),(target,d.bpm(),v)
 print("PASS source",kind,"AB"[key==m.B],target,v/100,"release",d.bpm()/100,"In" if locked else "Aut")
 return v,d.bpm()
if __name__=='__main__':
 init()
 for k in range(4):
    for key in (m.A,m.B):case(k,key,int(key==m.A))

 for i,bpm in enumerate([75,100,120,128,174,190,0,-1,-2,-3,-4]):
    case(i%4,m.A,i%2,bpm,156)
 case(2,m.B,0,90,140,True)
 print('PASS meter, isolation, silence, DC, sine, noise, one onset and In lock')
