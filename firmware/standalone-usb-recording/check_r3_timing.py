"""Replay R3 serial traffic byte by byte. The return path remains a model."""
import argparse,struct,json
from pathlib import Path
from tempfile import TemporaryDirectory
from check_dsp_master_runtime import OPTIONS,DUMP,source,fixture,banks,run_elf,UART_REPLY_BYTES
from check_dsp_trace_observer import assemble
from check_dsp_master_block_gate import resident_image,extract_region
from check_master_hardware_replay import read_record
from check_master_usb_session import Session,command,POLL,dsp_reply
from check_master_resident_startup import read_boot,AUTO_DELAY,linked_resident_stage,STOCK,ROOT
from master_mac import checked,MONITOR_SHA,TARGET_SHA,TARGET

def trains(seed, pair=None, *, stage=None):
    vsb=checked(next((ROOT/'固件交付/KDP8-R3').glob('*.vsb')),MONITOR_SHA)
    target=checked(ROOT/'固件交付/KDP8-R2'/TARGET,TARGET_SHA)
    if pair is not None:
        vsb,target=pair
    boot=read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')
    stage=stage if stage is not None else linked_resident_stage(AUTO_DELAY)[0]
    s=Session(STOCK.read_bytes()[256:],vsb[256:],boot,stage,delay=AUTO_DELAY,external_image=target)
    s.level(8192)
    from check_return_mode_matrix import UART_QUEUE
    from check_recording import read
    def cursors():
        return struct.unpack('<HHH',read(s.cpu,UART_QUEUE,6))
    for trial in range((seed-1)//2):
        s.stream(True)
        s.clock()
        s.clock()
        for _ in range(8):
            s.clock(64)
        if trial==0 and seed==5:
            # Start the comparison at the first measured idle position.
            s.cpu.mem_write(UART_QUEUE,struct.pack('<HH',94,94))
        s.stream(False)
        s.clock()
    s.stream(True)
    start=s.clock() or s.clock()
    retry=s.clock(64)
    assert start==command(seed,8192,65) and retry==start+POLL
    for i in range(6):
        assert s.clock(64)==retry
    assert s.clock(64)==b''
    if seed==5:
        directory=ROOT/'固件交付/KDP8-R3'
        first=json.loads((directory/'R3-20261213-134303-254efa.json').read_text())['rows']
        last=json.loads((directory/'R3-20261213-135149-76647f.json').read_text())['rows']
        assert all(r['opened']==r['claimed']==1 and r['uart_cursors']==[94,94] for r in first)
        assert all(r['opened']==r['claimed']==3 and r['token']==6 and r['uart_cursors']==[24,24] for r in last)
        print('Two reopenings, bytes per attempt',len(start)+7*len(retry),'modeled cursors and ring length',cursors())
        assert cursors()[:2]==(24,24)
    return start,retry

def schedule(start,retry):
    # Each UART byte takes 0.32 ms = 3.84 DSP blocks of four frames.
    # Start the DSP already in Standalone mode. Replay all seven retries on a missing ACK.
    out=[(0,v,0,0) for v in (0xb6,0x70,127)]
    for k,packet in enumerate([start]+[retry]*7):
        at=2+192*k
        for j,v in enumerate(packet,1):
            out.append((at+(96*j+24)//25,v,0,0))
    return out

def main():
    parser=argparse.ArgumentParser()
    for name in ('sim','assembler','objcopy'):
        parser.add_argument('--'+name,required=True)
    versions=parser.add_mutually_exclusive_group()
    versions.add_argument('--r4',action='store_true')
    versions.add_argument('--r5',action='store_true')
    args=parser.parse_args()
    captures=sorted((ROOT/'固件交付/通用诊断-一次安装测试').glob('Master-*.json'))
    samples,_=read_record(captures[0])

    with TemporaryDirectory() as tmp:
        def asm(src):
            return assemble(src,args.assembler,args.objcopy,Path(tmp))
        pair=None
        if args.r4 or args.r5:
            if args.r5:
                from build_r5 import build
            else:
                from build_r4 import build
            vsb,spi,stage,boot,candidate,sizes=build(asm)
            pair=(vsb,spi)
        else:
            candidate,sizes=resident_image(DUMP.read_bytes(),asm,rearm=True,autocal=True)
        code,extra=source(candidate)
        extra.update({a:extract_region(candidate,2,a,n) for a,n in sizes.items()})
        for seed in (5,1,3):
            commands=schedule(*trains(seed,pair))
            for kind in ('warmup','active','noise','inverted','truncated','swapped'):
                blocks=342 if kind=='warmup' else 526 if kind in ('active','noise') else 1500
                adc=[(tuple(x>>8 for x in (r[:2] if kind=='noise' else r[2:4])),tuple(x>>8 for x in r[2:4]))
                     for r in (samples*11)[:blocks*4]]
                _,wire=banks(28,blocks,adc_frames=adc,count=blocks,constant_gain=8192)
                for i in range(blocks*4):
                    at=i//4*128+64+(i%4)*16
                    left=struct.unpack_from('<i',wire,at)[0]
                    right=struct.unpack_from('<i',wire,at+8)[0]
                    if kind=='inverted': left,right=-left,-right
                    if kind=='truncated': left,right=left&~0xfff,right&~0xfff
                    if kind=='swapped': left,right=right,left
                    struct.pack_into('<i',wire,at,left)
                    struct.pack_into('<i',wire,at+8,right)
                if args.r5:
                    from check_r5_wiring import route_returns
                    route_returns(wire)
                inspect=((0x480000,12),(0xe7fdd4,24),(0xe7f980,24),(0xe9e918,4),(0xff803db0,4),(0xe93834,16))
                image=fixture(code,extra,None,asm,wire,28,blocks,3,False,configured=True,installed=True,
                              gate_commands=[c for c in commands if c[0]<blocks],serial_bytes=True,blocks=blocks,inspect=inspect)
                amount=sum(n for a,n in inspect)
                data=run_elf(args.sim,OPTIONS,image,blocks*192+16+UART_REPLY_BYTES+amount)
                off=len(data)-amount
                assert data[off+8:off+11]==bytes.fromhex('b6754d')
                assert struct.unpack_from('<I',data,off+12+8)[0]==seed
                active=kind in ('active','noise','warmup')
                assert bool(struct.unpack_from('<I',data,off+60)[0])==active
                assert struct.unpack_from('<I',data,off+44)[0]==(0 if active else seed)
                count=struct.unpack_from('<I',data,blocks*192+8)[0]
                reply=data[blocks*192+16:blocks*192+16+count]
                print('seed',seed,kind,blocks,'blocks, ACK bytes',count,flush=True)
                if (args.r4 or args.r5) and not active:
                    assert count==5*26,(count,reply.hex())
                    for i in range(5):
                        packet=reply[26*i:26*i+26]
                        value=sum(packet[7+3*k]<<(7*k) for k in range(5))
                        assert packet==bytes([0,24])+dsp_reply(value,68)
                        assert value>>24==seed
                        print(kind,hex(value)) if not i else None
                        assert (value&255)==72+(kind=='swapped')
                        assert bool(value&256)==(kind=='inverted')
                        assert ((value>>9)&32767)<= (15 if kind=='truncated' else 1 if kind=='inverted' else 0)
                    continue
                assert reply==(b'\x00\x18'+dsp_reply(seed,2) if kind in ('active','noise') else b'')
if __name__=='__main__':
    main()
