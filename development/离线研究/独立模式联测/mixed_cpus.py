"""Sequential MCU and DSP instruction simulation, not real-time or peripheral emulation."""
from envlab import HERE
from aux_receive import receive
from aux_wire import send,match
from unittest.mock import patch
import mixed_replay as dsp
from hashlib import sha256
from struct import pack
import json,sys
VECTORS=HERE/'mixed_vectors.json'

def producer():
    from pack_bench import (emulator,TEXT,STOP,TOP,WORK,SLOTS,META,
        UC_ARM_REG_PC,UC_ARM_REG_LR,UC_ARM_REG_SP,UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2)
    from packing import STOCK,VSB_SHA,dma_fixture,DMA_BANKS,OUTPUT,STATE,decode,call,ISR,read
    raw=STOCK.read_bytes()
    assert sha256(raw).hexdigest()==VSB_SHA
    fmt,done,_=dma_fixture(raw[256:],None)
    cpu,_,_=emulator(4)
    def transfer(seq,data,ctrl):
        if seq==0:cpu.mem_write(WORK,bytes(2048))
        slot=seq%3
        cpu.mem_write(SLOTS+slot*588,b''.join(data[i:i+12] for i in range(0,len(data),16)))
        cpu.mem_write(META+slot,bytes([48]))
        cursor=cpu.mem_read(META+7,1)[0]
        for i in range(48):
            cpu.mem_write(WORK+4*((cursor+i)%100),bytes(data[16*i+12:16*i+16]))
        cpu.mem_write(META+8,bytes([48]))
        cpu.mem_write(META+10,ctrl.ljust(8,b'\0')+bytes([len(ctrl)]))
        dest=cpu.mem_read(META+5,1)[0]
        for reg,val in [(UC_ARM_REG_R0,WORK),(UC_ARM_REG_R1,SLOTS),(UC_ARM_REG_R2,seq),
                        (UC_ARM_REG_SP,TOP),(UC_ARM_REG_LR,STOP|1)]:cpu.reg_write(reg,val)
        cpu.emu_start(TEXT|1,STOP,count=100000)
        assert cpu.reg_read(UC_ARM_REG_PC)==STOP and cpu.reg_read(UC_ARM_REG_R0)==0
        main=bytes(cpu.mem_read(WORK+1108,768))*2
        lane=main[dest*12:dest*12+576]
        wire=bytes(cpu.mem_read(WORK+400+236*slot,235))
        assert (lane,wire)==send(seq,data,ctrl)
        result=bytearray()
        for k in range(12):
            ch,_,_,tx0,tx2=DMA_BANKS[k%2]
            done.clear();done.add(ch)
            group=lane[48*k:48*k+48]
            fmt.mem_write(OUTPUT,b''.join(b'\0'+group[j:j+3] for j in range(0,48,3)))
            call(fmt,ISR)
            a,b=[decode(read(fmt,STATE+key,32)) for key in (tx0,tx2)]
            for i in range(0,8,2):
                for w in a[i:i+2]+b[i:i+2]:result.extend((w>>4).to_bytes(3,'little'))
        assert result==lane
        cpu.mem_write(META+6,bytes(1))
        cpu.mem_write(META+19+slot,bytes(1))
        return bytes(result),wire
    return transfer

def run(fresh=False):
    vectors={} if fresh else json.loads(VECTORS.read_text())
    make=producer() if fresh else None
    counts=[]; cycles=[]
    def transmit(seq,data,ctrl):
        key=sha256(pack('<I',seq)+data+ctrl).hexdigest()
        if fresh:
            lane,wire=make(seq,data,ctrl)
            if key in vectors:assert vectors[key]==(lane+wire).hex()
            vectors[key]=(lane+wire).hex()
        else:
            blob=bytes.fromhex(vectors[key]);lane,wire=blob[:576],blob[576:]
        assert (lane,wire)==send(seq,data,ctrl)
        counts.append(seq)
        return lane,wire
    def merge(seq,lane,wire):
        result,time=receive(seq,lane,wire)
        assert result and result==match(seq,lane,wire)
        cycles.append(time)
        return result
    dsp.render.cache_clear()
    label='fresh' if fresh else 'archived'
    with patch.object(dsp,'send',transmit),patch.object(dsp,'match',merge):
        dsp.check(label+' Cortex-M4 pack + 1.06 DMA -> Blackfin unpack')
    assert counts==[0,1,2,3]*28 and len(cycles)==112
    if fresh:VECTORS.write_text(json.dumps(vectors,indent=1)+'\n')
    print('PASS',len(counts),'blocks',len(vectors),'distinct,',len(counts)*48,'frames, decode sim cycles',min(cycles),max(cycles))
if __name__=='__main__':run('--fresh' in sys.argv)
