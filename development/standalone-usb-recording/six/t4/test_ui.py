from validate import *
from check_beat import Desk,MODE,ON,OFF
from struct import unpack
def run():
    scope()
    d=Desk()
    def program():return m.read(d.c,0x20000e71,1)[0]+1
    def get(n,index=0x3400,size=40):return d.p.transfer(m.request(0xc0,0xe7,n,index,size))
    print('header',get(0))
    assert get(0)[:4]==b'KDT4'
    for i,addr in enumerate([0,0x4a00,0x4a00,0x4a34,0x315c,0x3200,0xe70,0x2b4c,0x41a,0x540,0x666,0x1cac,0x1c8c,0x1c6c,0x1c4c,0x1ccc,0x1cec,0x1d0c,0x1d2c]):
        if i:assert get(i)==m.read(d.c,0x20000000+addr,40),(i,hex(addr))
    for args in [(0,0x3400,0),(1,0x3400,39),(1,0x3400,41),(1,0x3300,40),(19,),(65535,)]:
        assert get(*args) is None,args
    d.clear()
    d.service(100);d.service(200)
    print('request',d.wire.hex())
    assert d.wire.count(bytes.fromhex('b6787f'))==1
    print('PASS EP0 pages, lengths and deferred command')
    for number,delta in [(52,1),(52,127),(1,127),(120,1),(75,127),(75,1)]:
        d.program(number);d.clear();d.event(6,delta)
        print('ordinary',number,delta,program(),d.wire.hex())
        assert program()==(number-1+(1 if delta==1 else -1))%120+1
        assert bytes.fromhex('b6787e') not in d.wire
    d.program(52)
    d.event(8,106);d.event(9,116);d.touch(True)
    d.clear()
    d.keys(MODE);d.event(6,1);d.keys(0)
    print('selected',program(),d.wire.hex(),m.read(d.c,0x20003170,5).hex())
    assert program()==75
    assert b'\xb6\x78\x7e\xc6\x4a' in d.wire and OFF not in d.wire
    d.touch(False);d.clear();d.event(6,1)
    assert program()==76 and bytes.fromhex('b6787e') not in d.wire
    d.program(52);d.keys(MODE);d.event(6,127);d.keys(0)
    assert program()==51
    print('PASS 52 + Mode + clockwise -> UART arm and program 75, exit, wrap, normal',d.finish())
if __name__=='__main__':run()
