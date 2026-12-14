"""Replay the R6 wire timing through R7 and R8 while turning Master."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from struct import pack_into, unpack_from
from tempfile import TemporaryDirectory

from build_r8 import build, PREVIOUS, PREV_BIN
from check_dsp_master_runtime import OPTIONS, banks, fixture, run_elf, source
from check_dsp_master_block_gate import session_frame
from check_dsp_trace_observer import assemble
from check_r4_factory_lanes import ADC, read_record
from check_r6_hardware_marker import read_trace
from check_r5_wiring import route_returns
from extract_dsp_region import extract_region
from r6_monitor import unpack_reply
from r8_install import APP_SHA, SPI_SHA


def check(args, asm):
    image,target,_,_,new,sizes=build(asm)
    assert (sha256(image).hexdigest(),sha256(target).hexdigest())==(APP_SHA,SPI_SHA)
    old=(PREVIOUS/PREV_BIN).read_bytes()
    seen=read_trace()
    marker=seen[2:]+seen[:2]
    frames,_=read_record(ADC)
    n=120
    for factor in (1,8):
        def use(row):
            return tuple(max(-8388608,min(8388607,factor*(v>>8))) for v in row)
        sources=[(use(row[2:4]),use(frames[i+83][2:4])) for i,row in enumerate(frames[:4*n])]
        gain=8192
        dry,_=banks(28,n,count=n,constant_gain=gain,adc_frames=sources)
        route_returns(dry)
        wire=dry[:]
        # Authentic token 1 starts in the second frame of the DMA bank.
        for i in range(4*40+1,4*n):
            block,k=divmod(i,4)
            at=128*block+16*k
            j=((k-1)%4)*2
            pack_into('<i',wire,at,marker[j]<<8)
            pack_into('<i',wire,at+8,marker[j+1]<<8)
        cmds=[(0,0xb6,0x70,127)]+[(1,*item) for item in session_frame(1,gain,65)]
        cmds += [(i,0xb6,0x75,0x4d) for i in (26,36,52,90)]
        quiet=[(55,0xb6,0x16,0),(85,0xb6,0x16,127)]
        def run(blob, control):
            image,extra=source(blob)
            extra.update({a:extract_region(blob,2,a,size) for a,size in sizes.items()})
            all_cmds=sorted(cmds+control,key=lambda item:item[0])
            elf=fixture(image,extra,None,asm,wire,28,n,3,True,configured=True,
                        installed=True,gate_commands=all_cmds,blocks=n,master=127)
            info=run_elf(args.sim,OPTIONS,elf,n*192+400)
            count=unpack_from('<I',info,n*192+8)[0]
            fifo=info[n*192+16:n*192+16+count]
            assert [unpack_reply(fifo[i+2:i+26])[0] for i in range(0,count,26)]==[2,3,3]
            return [unpack_from('<48i',info,192*k) for k in range(n)]
        r7=run(old,quiet)
        r8=run(new,quiet)
        fixed=run(new,[])
        assert any(a[8:16]!=b[8:16] for a,b in zip(r8,fixed)) # knob moved locally
        for i,(a,b,c) in enumerate(zip(r7,r8,fixed)):
            assert a[:32]==b[:32] and a[33::2]==b[33::2],i
            assert b[32::2]==c[32::2],i
            if i>=41:
                assert b[32::2]==tuple(sample&~255 for sample in b[:8]),i
            else:
                assert a[32::2]==b[32::2],i
        peak=max(abs(v>>8) for block in r8[41:] for v in block[32::2])
        print('A+B with effect, input multiplier',factor,'recording peak',peak,
              'native Master moves, R8 pre-volume capture matches sample by sample.')


if __name__=='__main__':
    p=ArgumentParser()
    for arg in ('sim','assembler','objcopy'):
        p.add_argument('--'+arg,required=True)
    args=p.parse_args()
    with TemporaryDirectory() as tmp:
        check(args,lambda s:assemble(s,args.assembler,args.objcopy,Path(tmp)))
