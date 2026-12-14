"""Replay real R6 wire samples against the linked R7 release candidate."""
from argparse import ArgumentParser
from pathlib import Path
from struct import pack, unpack_from
from tempfile import TemporaryDirectory
from hashlib import sha256

from build_r7 import build
from check_dsp_master_block_gate import DUMP, session_frame
from check_dsp_master_runtime import source, fixture, run_elf, OPTIONS
from check_dsp_trace_observer import assemble
from check_r4_factory_lanes import ADC, read_record
from check_r6_hardware_marker import read_trace
from check_master_usb_session import Session, POLL, command, dsp_reply
from check_master_resident_startup import AUTO_DELAY, read_boot, ROOT, STOCK, CONTEXT, SUPERVISED_BASE, LOCAL_GUARD
from check_recording import INPUT, read
from check_return_mode_matrix import word
from check_ep0 import request
from extract_dsp_region import extract_region
from r6_monitor import RAW_PAGES, collect, unpack_reply
from r7_install import APP_SHA, SPI_SHA


def check(args, asm):
    real=read_trace()
    vsb,target,stage,_,dsp,sizes=build(asm)
    assert (sha256(vsb).hexdigest(),sha256(target).hexdigest())==(APP_SHA,SPI_SHA)
    native=source(DUMP.read_bytes())
    code,extra=source(dsp)
    extra.update({a:extract_region(dsp,2,a,n) for a,n in sizes.items()})
    rows,_=read_record(ADC)
    start, count, delay=102, 80, 28
    seed=1
    commands=[(0,0xb6,0x70,127)]+[(1,*m) for m in session_frame(seed,8192,65)]
    commands += [(i,0xb6,0x75,0x4d) for i in (26,36,52,68)]

    def data(offset=None,invalid=False):
        words=[]
        normal=real[2:]+real[:2]
        for block in range(count):
            for port in (0,1):
                for k in range(4):
                    t=start+4*block+k
                    a,b=rows[t][2:4],rows[t][:2]
                    ra,rb=rows[t-delay][2:4],rows[t-delay][:2]
                    if offset is not None and port==0 and 4*(block-40)+k>=offset:
                        start_index=2*((k-offset)%4)
                        m=normal[start_index:start_index+2]
                        ra=(m[0]<<8,(m[1]^invalid)<<8)
                    adc,ret=(b,ra) if port==0 else (a,rb)
                    words.extend((ret[0],adc[0],ret[1],adc[1]))
        return pack(f'<{len(words)}i',*words)

    def replay(banks,*,release=False):
        regs=(code,extra) if release else native
        args2=dict(configured=False,blocks=count,tremolo=False)
        if release:
            args2.update(installed=True,gate_commands=commands,configured=True)
        im=fixture(*regs,None,asm,banks,delay,count,0,**args2)
        if release and getattr(args,'elf',None):
            args.elf.write_bytes(im)
        return run_elf(args.sim,OPTIONS,im,count*192+(400 if release else 0))

    stock=replay(data())
    for offset,invalid in [(0,False),(1,False),(2,False),(3,False),(1,True)]:
        observed=replay(data(offset,invalid),release=True)
        at=count*192
        length=unpack_from('<I',observed,at+8)[0]
        fifo=observed[at+16:at+16+length]
        phases=[unpack_reply(fifo[i+2:i+26])[0] for i in range(0,length,26)]
        assert phases==([2,2,2] if invalid else [2,3,3]),phases
        first=40+bool(offset)
        for n in range(count):
            a,b=(unpack_from('<48i',x,n*192) for x in (stock,observed))
            assert a[:32]==b[:32] and a[33::2]==b[33::2],(offset,invalid,n)
            expected=a[32::2] if n<first or invalid else tuple(s&~255 for s in a[8:16])
            assert b[32::2]==expected,(offset,invalid,n)
        print('Physical marker shift',offset,'invalid',invalid,'phase',phases,'local and Master PCM verified.')

    boot=read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')
    arm=Session(STOCK.read_bytes()[256:],vsb[256:],boot,stage,delay=AUTO_DELAY,external_image=target)
    for _ in range(3):
        page=arm.pipe.transfer(request(0xc0,0xe7,0,0x3300,12))
        assert page==b'KDR7'+bytes(8)
        assert read(arm.cpu,SUPERVISED_BASE,len(stage))==stage
    for index,(_,address) in enumerate(RAW_PAGES,12):
        snippet=bytes([index])*32
        arm.cpu.mem_write(address,snippet)
        assert arm.pipe.transfer(request(0xc0,0xe7,index,0x3300,32))==snippet
        assert arm.pipe.transfer(request(0xc0,0xe7,index,0x3300,31)) is None
    assert arm.pipe.transfer(request(0xc0,0xe7,23,0x3300,32)) is None
    assert arm.pipe.transfer(request(0x40,0xe7,12,0x3300,0)) is None
    assert arm.start()==seed
    arm.ack(seed,2)
    for _ in range(7):
        assert arm.clock(64)==POLL
    assert arm.clock(64)==command(seed,6001,126)
    arm.ack(seed,10)
    arm.cpu.mem_write(INPUT,bytes(64))
    for _ in range(4):
        arm.pipe.service(LOCAL_GUARD)
    assert arm.clock(64)==command(seed,6001,127)
    arm.ack(seed,26)
    arm.ack(seed,32)
    assert arm.clock(64)==b'' and word(arm.cpu,CONTEXT)==0
    assert all(arm.clock(64)==b'' for _ in range(8))
    def status_get(page,length):
        return arm.pipe.transfer(request(0xc0,0xe7,page,0x3300,length))
    _,rows,error=collect(status_get,0.05,profile='KDR7')
    assert error is None and rows[0]['state']['profile']=='KDR7'
    assert len(rows[0]['buffers'])==11
    print('Linked ARM image keeps its stage intact on status reads and rolls back with the host still open.')


if __name__=='__main__':
    p=ArgumentParser()
    for k in ('sim','assembler','objcopy'):
        p.add_argument('--'+k,required=True)
    p.add_argument('--elf',type=Path)
    args=p.parse_args()
    with TemporaryDirectory() as tmp:
        check(args,lambda s:assemble(s,args.assembler,args.objcopy,Path(tmp)))
