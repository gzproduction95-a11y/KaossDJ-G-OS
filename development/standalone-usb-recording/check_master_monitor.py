"""Verify KDR3 against real USB handling on Unicorn. No physical USB connection."""
from struct import pack
from unittest import TestCase
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2
from build_master_monitor import build,ROOT,STOCK,AUTO_DELAY,read_boot
from check_recording import STATE,USB_BUFFER,RING_SLOT_BYTES,read
from check_ep0 import request
from check_master_usb_session import Session,command,CONTEXT
from check_return_mode_matrix import UART_QUEUE,UART_VECTOR,UART_BASE
from check_usb_timing import prepare_capture
from check_dma_capture import ssi_words
from master_monitor import CODE,INDEX,SIZES,collect,diagnosis,snapshot


def main():
    vsb,target,stage,_=build()
    stock=STOCK.read_bytes()[256:]
    boot=read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')
    def start(**kw):
        return Session(stock,vsb[256:],boot,stage,delay=AUTO_DELAY,external_image=target,**kw)
    s=start()
    def get(n):
        return s.pipe.transfer(request(0xc0,CODE,n,INDEX,SIZES[n]))
    assert diagnosis([snapshot(get)])[0]=='closed'
    for page,size in enumerate(SIZES):
        for bad in (size-1,size+1,65535):
            assert s.pipe.transfer(request(0xc0,CODE,page,INDEX,bad)) is None
    for n,k in ((12,INDEX),(65535,INDEX),(0,0),(0,INDEX+1)):
        assert s.pipe.transfer(request(0xc0,CODE,n,k,12)) is None
    assert s.pipe.transfer(request(0x40,CODE,0,INDEX,0)) is None
    assert get(0)[:4]==b'KDR3'
    before=read(s.cpu,CONTEXT,0x5f4)
    for j,addr in enumerate((STATE+0x8c,STATE+0x4c,STATE+0xcc,STATE+0x10c)):
        s.cpu.mem_write(addr,ssi_words([0]*8))
        assert get(0)[4+j]==0
        s.cpu.mem_write(addr,ssi_words([0]*7+[1]))
        assert get(0)[4+j]==1
    for i in range(3):
        addr=USB_BUFFER+i*RING_SLOT_BYTES
        s.cpu.mem_write(addr,bytes(32))
        assert get(0)[8+i]==0
        s.cpu.mem_write(addr+31,b'\x80')
        assert get(0)[8+i]==1
    assert read(s.cpu,CONTEXT,0x5f4)==before
    print('Rejected malformed lengths, indexes, pages, OUT. Seven activity flags including SSI framing-only silence passed.')
    s.link.uart_credit=1
    s.stream(True)
    assert s.clock()==b'' and s.clock()==b'\xb6'
    row=snapshot(get)
    assert row['uart_cursors']==[4,36] and diagnosis([row])[0]=='waiting'
    s.link.uart_credit=None
    for r,v in ((UC_ARM_REG_R0,UART_BASE),(UC_ARM_REG_R1,UART_VECTOR),(UC_ARM_REG_R2,UART_QUEUE)):
        s.cpu.reg_write(r,v)
    s.pipe.service(0xc7b6)
    assert s.link.wire[3:]==command(1,6001,AUTO_DELAY)
    for i in range(8):
        s.clock(64)
    assert diagnosis([snapshot(get)])[0]=='timeout'
    seed=s.start()
    s.ack(seed,2)
    assert diagnosis([snapshot(get)])[0]=='ready'
    s.ack(seed,3)
    row=snapshot(get)
    assert row['reply_phase']==3 and diagnosis([row])[0]=='delay'
    mock=[dict(row,wait=0,token=i,usb_slots=[0,0,0]) for i in range(3)]
    assert diagnosis(mock)[0]=='empty'
    mock[-1]['usb_slots']=[1,0,0]
    assert diagnosis(mock)[0]=='data'
    assert diagnosis([mock[-1]]*4)[0]=='paused'
    t=[0]
    def pause(seconds):
        t[0]+=seconds
    report=collect(get,0.3,lambda:t[0],pause)
    assert report['complete'] and len(report['rows'])==3
    with TestCase().assertRaises(RuntimeError):
        snapshot(lambda n:bytes(SIZES[n]))
    def drop(n):
        if t[0]>0.4:
            raise TimeoutError('drop')
        return get(n)
    partial=collect(drop,0.3,lambda:t[0],pause)
    assert not partial['complete'] and len(partial['rows'])==1
    # Run the delivered reader and JSON save path against native emulated EP0.
    from unittest.mock import patch
    from tempfile import TemporaryDirectory
    from pathlib import Path
    import json
    import master_monitor
    class SimulatedDevice:
        def _vendor_in(self,code,n,index,length,operation,*,report_transient):
            assert report_transient and (code,index,length)==(CODE,INDEX,SIZES[n])
            return s.pipe.transfer(request(0xc0,code,n,index,length))
    with TemporaryDirectory() as tmp, patch('sys.argv',['reader',tmp]), patch.object(master_monitor,'USBConnection') as device:
        device.return_value.__enter__.return_value=SimulatedDevice()
        master_monitor.main()
        saved,=Path(tmp).glob('R3-*.json')
        saved=json.loads(saved.read_text())
        assert saved['complete'] and saved['code']=='delay' and len(saved['rows'])>1
    print('UART queue backpressure, no-reply timeout, reopened stream, ACK 2 / 3, host summary and interrupted capture passed.')
    s=start(damaged_stage=True)
    assert diagnosis([snapshot(get)])[0]=='loader'
    s=start(host=False)
    assert get(0) is None
    ctrl=prepare_capture(stock,vsb[256:],controller=True,boot=boot)
    assert ctrl.transfer(request(0xc0,CODE,0,INDEX,12)) is None
    print('Bad stage visible. Unconfigured and Controller paths reject status.')


if __name__=='__main__':
    main()
