"""Desktop only. Insert B samples in emulated RAM at entry to the stock gain function."""
from pathlib import Path
from hashlib import sha256
import sys
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'standalone-usb-recording'))
from check_duplex_mcu import (STOCK, Session, AUTO_DELAY, duplex_configuration, STAGE_SECTOR,
   request, UC_HOOK_CODE, UC_ARM_REG_R0, UC_ARM_REG_R1, GAIN, RATE_REQUEST, INPUT,
   OUTPUT, pack, unpack, read, LOCAL_GUARD, playback_packet, read_dma_packet, stereo, CAPTURE_WAIT, word)
from build_duplex import read_boot, ROOT, RELEASE_VSB, RELEASE_BIN
folder=root/'固件交付/KDP8-R10.3'
app=(folder/RELEASE_VSB).read_bytes()
spi=(folder/RELEASE_BIN).read_bytes()
boot=read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')
stage=spi[STAGE_SECTOR:STAGE_SECTOR+3440]
stock=STOCK.read_bytes()[256:]
print('VSB',sha256(app).hexdigest())
def run(digital_a,inject_b,gain):
    s=Session(stock,app[256:],boot,stage,delay=AUTO_DELAY,external_image=spi,configuration=duplex_configuration(stock))
    cpu,pipe=s.cpu,s.pipe
    seed=s.start()
    s.ack(seed,2)
    s.ack(seed,3)
    assert pipe.transfer(request(1,11,1,2))==b''
    if digital_a:
        cpu.reg_write(UC_ARM_REG_R0,0x100)
        cpu.reg_write(UC_ARM_REG_R1,0)
        pipe.service(0x9fc6)
        s.clock(4)
        s.clock(4000)
    cpu.mem_write(GAIN+2,pack('<hh',8192,gain))
    cpu.mem_write(RATE_REQUEST-1,b'\x01')
    data=0x123040,-0x43310
    def replace(machine,*_):
        for j in range(4):
            machine.mem_write(INPUT+16*j+8,pack('<ii',data[0]<<8,data[1]<<8))
    if inject_b:cpu.hook_add(UC_HOOK_CODE,replace,begin=0x8100,end=0x8100)
    expected=bytearray()
    received=bytearray()
    rows=[]
    for tick in range(62):
        if tick in (0,1,12,24,36,48,60):playback_packet(pipe,data*48)
        pcm=pack('<16i',*((0x11000000+tick*256,-0x10000000,0xe000000,0xa000000)*4))
        expected.extend(bytes(24) if word(cpu,CAPTURE_WAIT) else stereo(pcm))
        cpu.mem_write(INPUT,pcm)
        pipe.service(LOCAL_GUARD)
        packet=read_dma_packet(pipe)
        if packet is not None: received.extend(packet)
        x=unpack('<16i',read(cpu,OUTPUT,64))
        rows.append(tuple(v for i,v in enumerate(x) if i%4<2))
        if tick>1:
            pair=data if inject_b else (0xe0000,0xa0000)
            assert x[2:4]==tuple(v*gain//8192*256 for v in pair),(tick,x[2:4],pair,gain)
            assert x[2::4]==(x[2],)*4 and x[3::4]==(x[3],)*4
            if digital_a:assert x[0]&~1023==data[0]<<8
    assert len(received)>=288 and any(received) and received==expected[:len(received)]
    return rows,len(received)
for a in (False,True):
    base=run(a,False,8192)
    for g in (4096,8192):
        assert run(a,True,g)==base
        print('PASS A digital',a,'B substitution gain',g,'A untouched, captured bytes',base[1])
