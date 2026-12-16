"""Use stock 1.06 button decoder and its actual event dispatcher, with UART recorded in RAM."""
from envlab import ROOT
from check_duplex_mcu import STOCK, UC_HOOK_CODE, UC_ARM_REG_R0, UC_ARM_REG_R1, read
from check_recording import fixture,call,return_from_boundary,GAIN
from check_master import MODE,CONTROL_ACTIVE
from hashlib import sha256
from struct import unpack_from
import json
vsb=STOCK.read_bytes()
assert sha256(vsb).hexdigest()=='a15e48a3926e47bcb90dae2f6b2657a8adde3b102c687e0efabbba115156a2e5'
stock=vsb[256:]
keys={'mode':8,'tap':29,'A':4,'B':25,'fxA':6,'fxB':31}
expected=[0x1b,0x17,0x2b,0x5a,0x3d,0x6c]
def decode():
    cpu=fixture(stock,None)
    call(cpu,0x77b8)
    assert read(cpu,MODE,1)==b'\0'
    cpu.mem_write(CONTROL_ACTIVE,b'\1')
    events=[]; uart=[]
    def on_event(m,*_):
        v=m.reg_read(UC_ARM_REG_R0)
        events.append([v>>8&255,v>>24])
    def on_tx(m,*args):
        uart.append(read(m,m.reg_read(UC_ARM_REG_R0),m.reg_read(UC_ARM_REG_R1)).hex())
        return_from_boundary(m,*args)
    for a,f in [(0x7780,on_event),(0xc7a2,on_tx),(0xb50c,return_from_boundary)]:
        cpu.hook_add(UC_HOOK_CODE,f,begin=a,end=a)
    def setkeys(mask):
        for g in (0,1):
            cpu.reg_write(UC_ARM_REG_R0,mask>>(16*g)&65535)
            cpu.reg_write(UC_ARM_REG_R1,g)
            call(cpu,0x9fc6)
        assert int.from_bytes(read(cpu,0x20001ba4,4),'little')==mask
    ids=[stock[0xfc9a-0x5000+b] for b in keys.values()]
    assert ids==expected
    result={}
    for combo in [('fxA',),('fxB',),('mode','A'),('mode','B'),('mode','tap'),('tap','A'),('tap','B')]:
        events.clear();uart.clear()
        a=1<<keys[combo[0]]
        b=0 if len(combo)==1 else 1<<keys[combo[1]]
        for mask in ([a,a,0] if not b else [a,a|b,a|b,a,0]):
            setkeys(mask)
            if not b:call(cpu,0x76d0)
        assert events==[[ids[list(keys).index(k)],127] for k in combo]+[[ids[list(keys).index(k)],0] for k in reversed(combo)]
        result['+'.join(combo)]=dict(events=events.copy(),commands=uart.copy())
    return result
if __name__=='__main__':print(json.dumps(decode(),indent=2))
