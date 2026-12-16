"""R4 DSP FIFO → real Thumb parser → EP0 → host, using emulated peripherals."""
from argparse import ArgumentParser
from tempfile import TemporaryDirectory
from pathlib import Path
from hashlib import sha256
from struct import unpack_from
from build_r4 import build,ROOT,STOCK
from r4_install import APP_SHA,SPI_SHA
from check_dsp_master_runtime import fixture,source,run_elf,banks,OPTIONS,UART_REPLY_BYTES
from check_dsp_trace_observer import assemble
from check_dsp_master_block_gate import extract_region
from check_master_usb_session import Session,dsp_reply,POLL,request
from check_master_resident_startup import AUTO_DELAY,read_boot
from check_master_hardware_replay import read_record
from check_r3_timing import schedule,trains
from master_monitor import snapshot,diagnosis,diagnostic,CODE,INDEX,SIZES


def check(args,asm):
    if args.r7:
        from build_r7 import build as link
        from r7_install import APP_SHA as app_sha,SPI_SHA as spi_sha
    elif args.r6:
        from build_r6 import build as link
        from r6_install import APP_SHA as app_sha,SPI_SHA as spi_sha
    elif args.r5:
        from build_r5 import build as link
        from r5_install import APP_SHA as app_sha,SPI_SHA as spi_sha
    else:
        link,app_sha,spi_sha=build,APP_SHA,SPI_SHA
    vsb,target,stage,_,dsp,sizes=link(asm)
    assert sha256(vsb).hexdigest()==app_sha and sha256(target).hexdigest()==spi_sha
    boot=read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')
    app=vsb[256:]
    code,extra=source(dsp)
    extra.update({a:extract_region(dsp,2,a,n) for a,n in sizes.items()})
    captured=read_record(next((ROOT/'固件交付/通用诊断-一次安装测试').glob('Master-47*.json')))[0]
    start,retry=trains(5,(vsb,target),stage=stage)
    def run(kind):
        commands=schedule(start,retry)
        n=526
        if kind=='no_start':
            commands=commands[:3]+commands[69:72]
        if kind=='short':
            # Poll before the 96 frame autocal window can have filled.
            commands=commands[:36]+[(131+i,b,0,0) for i,b in enumerate(POLL)]
            n=140
        if kind=='pilot_loss':
            adc=[((0,0),tuple(x>>8 for x in r[2:4])) for r in (captured*4)[:4*n]]
        else:
            adc=[(tuple(x>>8 for x in r[2:4]),(0,0)) for r in (captured*4)[:4*n]]
        _,wire=banks(28,n,count=n,constant_gain=8192,adc_frames=adc)
        if kind=='swapped':
            for i in range(4*n):
                pos=i//4*128+64+i%4*16
                wire[pos:pos+4],wire[pos+8:pos+12]=wire[pos+8:pos+12],wire[pos:pos+4]
        if args.r5 or args.r6 or args.r7:
            from check_r5_wiring import route_returns
            route_returns(wire)
        image=fixture(code,extra,None,asm,wire,28,n,3,False,configured=True,installed=True,
                      gate_commands=[c for c in commands if c[0]<n],serial_bytes=True,blocks=n)
        data=run_elf(args.sim,OPTIONS,image,n*192+16+UART_REPLY_BYTES)
        count=unpack_from('<I',data,n*192+8)[0]
        assert count and count%26==0,(kind,count)
        return [data[n*192+18+i:n*192+42+i] for i in range(0,count,26)]
    for kind,expected in [('no_start',64),('short',66),('swapped',68),('pilot_loss',69),('normal',2)]:
        replies=run(kind)
        s=Session(STOCK.read_bytes()[256:],app,boot,stage,delay=AUTO_DELAY,external_image=target)
        s.level(8192)
        for attempt in range(3):
            s.stream(True)
            sent=s.clock() or s.clock()
            if attempt<2:
                for _ in range(8):
                    s.clock(64)
                s.stream(False)
                s.clock()
        assert sent==start
        def get(n):
            return s.pipe.transfer(request(0xc0,CODE,n,INDEX,SIZES[n]))
        for packet in replies:
            assert packet[-1]==expected
            s.clock(64)
            s.link.feed(b'\xd8\x07'+packet[:10],2)
            assert snapshot(get,r6=args.r6 or args.r7)['dsp'] is None
            s.link.feed(packet[10:]+b'\xd8\x0f',2)
        for _ in range(8-len(replies)):
            s.clock(64)
        rows=[snapshot(get,r6=args.r6 or args.r7) for _ in range(3)]
        result=diagnosis(rows)
        print(kind,result)
        if expected==2:
            assert result[0]==('stopping' if args.r7 else 'ready') and rows[-1]['phase']==2
        else:
            assert result[0]==f'dsp_{expected}' and rows[-1]['phase']==0 and rows[-1]['seed']==0
        if kind=='swapped':
            d=rows[-1]['dsp']
            if args.r6 or args.r7:
                assert d['mean_error']==32767
            else:
                assert (d['source'],d['delay'],d['mean_error'])==('R',28,0)
            for i in range(24):
                corrupted=bytearray(packet)
                corrupted[i]^=1
                assert diagnostic(corrupted,6,8192,0) is None
            assert diagnostic(packet,8,8192,0) is None
    for phase in (65,67):
        assert diagnostic(dsp_reply(5,phase),6,8192,0)==dict(status=phase)
    print('R7' if args.r7 else 'R6' if args.r6 else 'R5' if args.r5 else 'R4','reports through both simulated processors and USB passed. 65/67 host parser only.')


if __name__=='__main__':
    parser=ArgumentParser()
    for name in ('sim','assembler','objcopy'):
        parser.add_argument('--'+name,required=True)
    versions=parser.add_mutually_exclusive_group()
    versions.add_argument('--r5',action='store_true')
    versions.add_argument('--r6',action='store_true')
    versions.add_argument('--r7',action='store_true')
    args=parser.parse_args()
    with TemporaryDirectory() as tmp:
        check(args,lambda src:assemble(src,args.assembler,args.objcopy,Path(tmp)))
