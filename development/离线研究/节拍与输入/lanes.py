"""Desktop-only, exercise the shipped R10.3 DSP without generating firmware."""
import sys
from pathlib import Path
from hashlib import sha256
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'standalone-usb-recording'))
from check_duplex_dsp import (read_trace, banks, source, extract_region, REGIONS,
    route_returns, session_frame, fixture, run_elf, OPTIONS, assemble, TemporaryDirectory,
    pack_into, unpack_from, ArgumentParser)
from check_dsp_trace_layout import loaded_ranges
import check_dsp_master_runtime as runtime
from unittest.mock import patch
from contextlib import nullcontext
from check_dsp_background_layout import HEAP_LENGTH


raw=(ROOT/'固件交付/KDP8-R10.3/KDP8_R10.3_DSP.bin').read_bytes()
heap_end=0xe00001+unpack_from('<I',extract_region(raw,2,HEAP_LENGTH,4))[0]
print('DSP image',sha256(raw).hexdigest())
image, extra = source(raw)
for a,b in loaded_ranges(raw)[1]:
    if 0xe7f100<=a<0xe80000:
        extra[a]=extract_region(raw,2,a,b-a)
marker=read_trace()
N=112
def render(a_pcm=False,b_pcm=False,a_delta=0,b_delta=0,fx=False,master=127,reserve=0):
    signal=[]
    for i in range(N*4):
        a,b=620000+i*99,-130000-i*88
        if 64*4<=i<86*4:
            a+=a_delta
            b+=b_delta
        signal.append(((a,-a),(b,-b)))
    samples,_=banks(28,N,adc_frames=signal,count=N,constant_gain=8192)
    route_returns(samples)
    for i in range(161,N*4):
        block,step=divmod(i,4)
        pos=block*128+step*16
        for ch in (0,1):
            sample=(0x08000000+i*0x4000)*(1 if not ch else -1)
            m=marker[2*((step-1)%4)+ch]<<8
            if 60<=block<96:
                if a_pcm: m=sample|((step^(3*ch))<<8)
                if b_pcm: pack_into('<i',samples,pos+64+ch*8,sample)
            pack_into('<i',samples,pos+ch*8,m)
    commands=[(0,0xb6,0x70,127)]+[(1,*msg) for msg in session_frame(1,8192,65)]
    commands += [(i,0xb6,0x75,0x4d) for i in (26,36,52,66,94)]
    old_call=runtime.call
    scratch=0x699000
    def observe_call(address,*args):
        code=old_call(address,*args)
        if address==0xea0fb0 and args==(3,):
            code+=runtime.constant(8,scratch)+runtime.halfwords(0x9300) # [P0]=R0 in the test harness
        return code
    with patch.object(runtime,'call',observe_call) if reserve else nullcontext():
        elf=fixture(image,extra,None,asm,samples,28,N,3 if fx else 0,fx,
                configured=True,installed=True,gate_commands=commands,blocks=N,master=master,
                preallocate=reserve,inspect=((scratch,4),) if reserve else ())
    opts=[x for x in OPTIONS if not x.startswith('--watch-cycles-break')]
    res=run_elf(args.sim,[*opts,'--watch-cycles-break=100000000'],elf,N*192+400+(4 if reserve else 0))
    if reserve:
        ptr=unpack_from('<I',res,len(res)-4)[0]
        print('requested',reserve,'returned',hex(ptr),'heap boundary',hex(heap_end),flush=True)
        if reserve>=0x80000: assert not ptr
        else: assert 0xe00000<=ptr<ptr+reserve<=heap_end
    rows=[unpack_from('<48i',res,b*192) for b in range(76,86)]
    assert all(row[32::2]==tuple(x&~255 for x in row[:8]) for row in rows)
    if not master: assert all(not any(row[8:16]) for row in rows)
    return tuple(row[:8] for row in rows)

if __name__=='__main__':
    parser=ArgumentParser()
    for name in ('sim','assembler','objcopy'): parser.add_argument('--'+name,required=True)
    args=parser.parse_args()
    with TemporaryDirectory() as temp:
        def asm(content): return assemble(content,args.assembler,args.objcopy,Path(temp))
        distinct=set()
        for a,b in [(False,False),(False,True),(True,False),(True,True)]:
            ref=render(a,b)
            da=ref!=render(a,b,a_delta=350000)
            db=ref!=render(a,b,b_delta=350000)
            print('return A/B digital',a,b,'mix reacts to analog A/B',da,db,flush=True)
            assert (da,db)==(not a,not b)
            distinct.add(ref)
            if b:
                assert render(a,b,fx=True)!=ref
                assert render(a,b,master=0)==ref
        assert len(distinct)==4
        test=render(True,True,fx=True)
        for size in (14264,22456,65536,0x80000):
            assert render(True,True,fx=True,reserve=size)==test
        print('PASS: four distinct mixes. B replacement retains tremolo response and pre-master return.')
