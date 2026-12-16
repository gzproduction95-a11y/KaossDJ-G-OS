"""Check the exact new DSP trace against the existing R8 audio and native buffers."""
from argparse import ArgumentParser
from pathlib import Path
from struct import iter_unpack, pack, pack_into, unpack_from
from tempfile import TemporaryDirectory

from build_r8 import OUT
from check_dsp_master_block_gate import session_frame
from check_dsp_master_runtime import OPTIONS, banks, fixture, run_elf, source
from check_dsp_trace_observer import assemble
from check_r4_factory_lanes import ADC, read_record
from check_r5_wiring import route_returns
from check_r6_hardware_marker import read_trace
from dsp_r9_layout import CODE, STATE, STATE_BYTES, add_probe
from extract_dsp_region import extract_region
from r6_monitor import unpack_reply
from r8_install import BIN, SPI_SHA, checked

REGIONS=((0xe7f600,396),(0xe7f800,420),(0xe7fa00,452),(0xe7fc00,492),(0xe7fe00,464))
FIFO=(0xacb860,26*210)


def verify(sim,asm):
    positive=read_trace()
    marker=positive[2:]+positive[:2]
    prior=checked(OUT/BIN,SPI_SHA)
    latest,sizes=add_probe(prior,asm)
    rows,_=read_record(ADC)
    n=760
    frames=[(tuple(x>>8 for x in a[2:4]),tuple(x>>8 for x in b[2:4]))
            for a,b in zip(rows*6,(rows[78:]+rows[:78])*6)]
    dry,_=banks(28,n,adc_frames=frames,count=n,constant_gain=8192)
    route_returns(dry)
    for i in range(161,4*n):
        block,k=divmod(i,4)
        base=128*block+16*k
        j=2*((k-1)%4)
        pack_into('<i',dry,base,marker[j]<<8)
        pack_into('<i',dry,base+8,marker[j+1]<<8)
    commands=[(0,0xb6,0x70,127)]+[(1,*m) for m in session_frame(1,8192,65)]
    commands.extend((i,0xb6,0x75,0x4d) for i in (26,36,52,*range(550,733)))
    def once(raw,extra_regions):
        image,extra=source(raw)
        extra.update({a:extract_region(raw,2,a,size) for a,size in (*REGIONS,*extra_regions)})
        fields=(FIFO,)+(((STATE,STATE_BYTES),) if extra_regions else ())
        simopts=[x for x in OPTIONS if not x.startswith('--watch-cycles-break')]
        simopts+=['--watch-cycles-break=100000000']
        elf=fixture(image,extra,None,asm,dry,28,n,3,True,configured=True,installed=True,
                    gate_commands=commands,blocks=n,inspect=fields)
        result=run_elf(sim,simopts,elf,n*192+400+sum(sz for _,sz in fields))
        count=unpack_from('<I',result,n*192+8)[0]
        start=n*192+400
        out=result[start:start+count]
        assert count%26==0
        return result[:n*192],[unpack_reply(out[k+2:k+26]) for k in range(0,count,26)],result[start+FIFO[1]:]

    audio1,replies1,_=once(prior,())
    audio2,replies2,frozen=once(latest,tuple(sizes.items()))
    assert audio2==audio1
    assert set(x[0] for x in replies1)=={2,3}
    assert len([x for x in replies2 if x[0]<33])>=90
    assert all(x[0] in (2,3) for x in replies2 if x[0]<33)
    parts={(phase-33 if phase<64 else phase-39):word for phase,word in replies2 if phase>=33}
    assert len(parts)==89 and parts[0]==1
    assert pack('<88I',*(parts[i] for i in range(1,89)))==frozen[16:16+88*4]
    assert unpack_from('<2I',frozen)==(1,513)
    captured=pack('<32I',*(parts[i] for i in range(1,33)))
    match=[i for i in range(n) if dry[i*128:(i+1)*128]==captured]
    assert len(match)==1,match
    block=unpack_from('<48I',audio2,match[0]*192)
    assert tuple(parts[i] for i in range(33,49))==block[:16]
    assert tuple(parts[i] for i in range(49,57))==block[32::2]
    assert parts[73] != 0 and parts[79]==8192 and parts[80]==28
    print('R8 and probe audio are identical for',n,'blocks.')
    print('Coherent DSP block',match[0],'has exact SPORT0/1, pre/post Master, actual TX and Master gain target.')
    return replies2


if __name__=='__main__':
    p=ArgumentParser()
    for arg in ('sim','assembler','objcopy'):
        p.add_argument('--'+arg,required=True)
    args=p.parse_args()
    with TemporaryDirectory() as tmp:
        verify(args.sim,lambda s:assemble(s,args.assembler,args.objcopy,Path(tmp)))
