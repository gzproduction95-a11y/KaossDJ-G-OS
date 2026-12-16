from revision import *
candidate.build6=build6
from test_meter import Desk,TAP,m,init,ADDR
from unicorn.arm_const import UC_ARM_REG_R4,UC_ARM_REG_R5
def expected(x):
    a,b=divmod(x,10)
    rounded_tenths=a+int(b>=5)
    whole,digit=divmod(rounded_tenths,10)
    return whole*100+(0 if digit<4 else 50 if digit<7 else 100)
def all_values():
    d=Desk()
    c=d.c
    c.hook_del(d.stack)
    c.reg_write(UC_ARM_REG_R4,ADDR)
    c.reg_write(UC_ARM_REG_R5,ADDR-144)
    for t in range(4000,30001):
        c.mem_write(ADDR+32,pack('<I',t))
        c.emu_start(0xfa89,0x6c7a,count=40)
        assert c.reg_read(m.UC_ARM_REG_PC)==0x6c7a
        assert c.reg_read(m.UC_ARM_REG_R0)==d.bpm()==expected(t),(t,d.bpm())
    print('PASS 26001 BPM values 40.00 through 300.00 at native tempo application')
def panel():
    for key in (m.A,m.B):
        d=Desk()
        calls=[]
        for function in (0x6c7a,0xa440):
            d.c.hook_add(m.UC_HOOK_CODE,lambda c,addr,*args:calls.append((addr,d.bpm())),begin=function,end=function)
        for i,raw in enumerate([8900,8905,8915,8925,8934,8935,8944,8945,8955,8964,8965,8975,8985,8994,8995,8998,8999,9001,9005,13997,14005,11950,19999]):
            d.keys(TAP);d.keys(TAP|key);d.service(1000*i+200)
            assert m.read(d.c,ADDR,1)==bytes([1 if key==m.A else 2])
            d.c.mem_write(ADDR+32,pack('<I',raw))
            calls.clear()
            d.keys(TAP if i%2 else key);d.service(1000*i+600)
            d.keys(0);d.service(1000*i+700)
            want=expected(raw)
            assert d.bpm()==want and (0x6c7a,want) in calls and (0xa440,want) in calls,(raw,d.bpm(),calls)
            print('PASS', 'AB'[key==m.B],raw/100,'->',d.bpm()/100)
    d=Desk();d.sync();d.keys(TAP);d.keys(TAP|m.B);d.service(4050)
    d.c.mem_write(ADDR+32,pack('<I',13997))
    d.keys(0);d.service(4100)
    assert d.bpm()==12000
    print('PASS Aut external MIDI lock takes priority')
if __name__=='__main__':
    init();panel();all_values()
    print('PASS all automatic rounding checks')
