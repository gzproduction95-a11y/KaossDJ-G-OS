"""Matched R4/R5 comparison. Captured ADCs; modeled returns with identical delay on both decks."""
from argparse import ArgumentParser
from pathlib import Path
from struct import pack, unpack_from
from tempfile import TemporaryDirectory
from hashlib import sha256
from check_dsp_master_runtime import source, fixture, run_elf, OPTIONS, DUMP, DUMP_SHA
from check_dsp_trace_observer import assemble
from check_r4_factory_lanes import ADC, read_record
from check_r4_observation import observation
from extract_dsp_region import extract_region
from check_dsp_master_block_gate import session_frame
from check_master_usb_session import dsp_reply
from build_r5 import build,PREV,PREV_BIN,PREV_SPI
from r5_install import SPI_SHA, APP_SHA
from master_monitor import diagnostic


def check(args,asm):
    app,spi,_,_,new,sizes=build(asm)
    assert sha256(spi).hexdigest()==SPI_SHA and sha256(app).hexdigest()==APP_SHA
    old=(PREV/PREV_BIN).read_bytes()
    assert sha256(old).hexdigest()==PREV_SPI
    stock=DUMP.read_bytes()
    assert sha256(stock).hexdigest()==DUMP_SHA
    rows,_=read_record(ADC)
    expected=observation()
    n=48
    # Chosen to demonstrate that the recorded diagnostic can occur under this wiring.
    start=102
    regions=[]
    for raw in (old,new):
        code,extra=source(raw)
        extra.update({a:extract_region(raw,2,a,size) for a,size in sizes.items()})
        regions.append((code,extra))
    commands=[(0,0xb6,0x70,127)]+[(1,*m) for m in session_frame(1,8192,65)]
    commands += [(i,0xb6,0x75,0x4d) for i in (26,46)]
    for delay in (28,0,4,16,32,60,64):
        banks=bytearray()
        for block in range(n):
            for port in (0,1):
                for k in range(4):
                    t=start+4*block+k
                    a,b=rows[t][2:4],rows[t][:2]
                    ra,rb=rows[t-delay][2:4],rows[t-delay][:2]
                    adc,returned=(b,ra) if port==0 else (a,rb)
                    banks+=pack('<4i',returned[0],adc[0],returned[1],adc[1])
        base=fixture(*source(stock),None,asm,banks,delay,n,0,False,configured=False,blocks=n)
        reference=run_elf(args.sim,OPTIONS,base,n*192)
        assert any(reference[i*192:i*192+64].strip(b'\0') for i in range(n))
        for rev,reg in enumerate(regions,4):
            image=fixture(*reg,None,asm,banks,delay,n,0,False,configured=True,installed=True,
                          gate_commands=commands,blocks=n)
            data=run_elf(args.sim,OPTIONS,image,n*192+400)
            assert data[:n*192]==reference, (rev, delay, 'pre-switch audio')
            count=unpack_from('<I',data,n*192+8)[0]
            assert count and count%26==0
            packet=data[n*192+16+count-24:n*192+16+count]
            if rev==4:
                assert packet[-1]==68
                if delay==28:
                    print('R4', diagnostic(packet,2,8192,0))
                    assert packet==dsp_reply(expected,68),packet.hex()
            else:
                assert packet==dsp_reply(1,2),packet.hex()
        print('Equal wiring, delay',delay,': R4 rejected, R5 ready. Local and serial PCM matched factory.')


    from check_dsp_master_block_gate import check as compare, STOP_GAIN, reconstruction, banks
    from check_automatic_master import expected_tag
    # Real ARM gain formatting is tested separately. Here deliver a known marker
    # and exercise the DSP stop, reject a one-bit error, then rearm on the other seed.
    n=120
    delay=28
    samples=[(tuple(v>>8 for v in r[2:4]),tuple(v>>8 for v in r[:2])) for r in rows[:n*4]]
    stock_audio,_=banks(delay,n,adc_frames=samples,count=n,constant_gain=8192)
    def send(t,seed,gain,action):
        return [(t,*m) for m in session_frame(seed,gain,action)]
    seq=[(0,0xb6,0x70,127)]+send(1,1,8192,65)+send(46,1,STOP_GAIN,126)+send(49,1,STOP_GAIN,127)+send(62,3,8192,65)
    seq.extend((t,0xb6,0x75,0x4d) for t in (26,36,43,47,51,55,56,87,97,104))
    seq.sort(key=lambda c:c[0])
    dry={k:(reconstruction(stock_audio,k,delay,STOP_GAIN),0) for k in range(51,60)}
    dry[52][0][-1]+=1
    markers={k:(expected_tag(8192,seed),0) for k,seed in [(39,1),(100,3)]}
    _,answers=compare(args.sim,asm,source(stock),regions[1],delay,seq,39,{**dry,**markers},
                    {39:8192,100:8192},None,rollback=(46,55),reopen=(62,100),reconstruct_on_accept=True,
                    adc_frames=samples,blocks=n,constant_gain=8192,cross_return=True)
    phases=[a[-1] for a in answers]
    print('DSP stop and rearm',phases)
    assert phases==[2,3,10,26,26,32,2,2,3],phases


if __name__=='__main__':
    parser=ArgumentParser()
    for arg in ('sim','assembler','objcopy'):
        parser.add_argument('--'+arg,required=True)
    args=parser.parse_args()
    with TemporaryDirectory() as tmp:
        check(args,lambda s:assemble(s,args.assembler,args.objcopy,Path(tmp)))
