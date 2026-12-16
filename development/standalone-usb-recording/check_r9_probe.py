"""Replay DSP replies through the native TM4C receiver and the Mac decoder."""
from argparse import ArgumentParser
from pathlib import Path
from struct import pack, unpack_from
from tempfile import TemporaryDirectory

from build_r9 import build
from check_dsp_trace_observer import assemble
from check_dma_capture import ssi_words
from check_ep0 import request
from check_master_combined import ARCHIVE, AUTO_DELAY, STOCK, read_boot
from check_master_usb_session import Session
from check_r9_dsp_probe import verify
from master_monitor import CODE, INDEX
from r6_monitor import RAW_PAGES, Trace, collect, report_dsp, ssi, unpack_reply


def packet(phase,value):
    check=phase
    body=bytearray.fromhex('b6724d')
    for offset in range(0,35,7):
        digit=(value>>offset)&127
        check^=digit
        body.extend((0xb6,0x73,digit))
    return bytes(body)+bytes((0xb6,0x74,check,0xb6,0x75,phase))


def check(args,asm):
    values=[0,1,-1,0x7fffff,-0x800000,0x234567,-0x234567,0x1000]
    raw=bytearray(ssi_words(values))
    for i in range(0,len(raw),4):
        raw[i+1]|=0x3c
    assert ssi(raw,receive=True)==values
    tx=[]
    for i,value in enumerate(values):
        pcm=(value<<4)&0xfffffff
        tx.extend(((pcm>>14)|(i%2<<14),(pcm&0x3fff)|((2+i%2)<<14)))
    assert ssi(pack('<16H',*tx))==values

    replies=verify(args.sim,asm)
    vsb,target,stage,*_=build(asm)
    session=Session(STOCK.read_bytes()[256:],vsb[256:],read_boot(ARCHIVE),stage,
                    delay=AUTO_DELAY,external_image=target)
    session.level(8192)
    session.stream(True)
    assert session.clock() or session.clock()
    def read_page(i,size):
        return session.pipe.transfer(request(0xc0,CODE,i,INDEX,size))

    assert read_page(0,4)==b'KDR9' and read_page(0,12) is None
    trace=Trace('KDR9')
    for phase,value in replies:
        frame=packet(phase,value)
        assert unpack_reply(frame)==(phase,value)
        session.link.feed(frame,2)
        trace.feed(read_page(1,60))
    assert unpack_from('<2I',read_page(1,60))==(1,3)
    report=report_dsp(trace)
    assert trace.complete and report['state']['delay_frames']==28
    assert report['state']['deck_a_hold_q13']==8192
    assert report['tx_equals_pre_master'],report['pcm24']
    assert report['markers']['A 主控回传']['rotations']==[3],report['markers']
    for i,(_,addr) in enumerate(RAW_PAGES,12):
        sample=bytes([i])*32
        session.cpu.mem_write(addr,sample)
        assert read_page(i,32)==sample
        assert read_page(i,31) is None and read_page(i,33) is None
    assert read_page(23,32) is None
    assert session.pipe.transfer(request(0x40,CODE,12,INDEX,0)) is None

    raw=bytearray(read_page(1,60))
    bad=bytearray(packet(33,1))
    bad[20]^=1
    assert unpack_reply(bad) is None
    raw[16:40]=packet(33,2)
    trace.feed(raw)
    assert not trace.complete and not trace.words
    first_report,rows,error=collect(read_page,0.05,profile='KDR9')
    assert not first_report.complete and rows and error is None
    assert len(rows[-1]['buffers'])==11
    print('89 DSP pieces passed through native UART, native EP0 and Mac decoder. All 11 MCU pages are bounded.')


if __name__=='__main__':
    parser=ArgumentParser()
    for name in ('sim','assembler','objcopy'):
        parser.add_argument('--'+name,required=True)
    args=parser.parse_args()
    with TemporaryDirectory() as tmp:
        check(args,lambda text:assemble(text,args.assembler,args.objcopy,Path(tmp)))
