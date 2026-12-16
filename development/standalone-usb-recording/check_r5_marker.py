"""Run the delivered R5 DSP with the observed seed, real ADCs and modeled marker alignment."""
from argparse import ArgumentParser
from hashlib import sha256
from json import loads
from pathlib import Path
from struct import pack, unpack_from
from tempfile import TemporaryDirectory
from check_dsp_master_runtime import source, fixture, run_elf, OPTIONS
from check_dsp_trace_observer import assemble
from check_r4_factory_lanes import ADC, read_record
from extract_dsp_region import extract_region
from check_dsp_master_block_gate import session_frame
from check_automatic_master import expected_tag
from check_master_usb_session import dsp_reply
from watch_recording import OUT, ack, summary
from r5_install import SPI_SHA, BIN


def check(args, asm):
    report=loads((OUT/'观察-20261214-001444-811530.json').read_text())
    rows=report['rows']
    assert not report['error'] and len(rows)==43
    assert all(r['profile']=='KDR5' and r['seed']==1 and r['phase']==2 and
               r['gain_hold']==8192 and r['usb_slots']==[0,0,0] for r in rows)
    assert summary(rows)['valid_ack_snapshots']=={2:24}
    assert summary(rows+[dict(rows[0],opened=2,claimed=2,phase=0,seed=3)])['samples']==1
    for row in rows:
        raw=bytes.fromhex(row['reply_hex'])
        assert ack(raw,1,row['reply_fill'])==row['checked_ack']
        if row['checked_ack']:
            assert raw==dsp_reply(1,2)
            assert ack(raw,2,0) is None and ack(raw,1,1) is None
            for bit in range(192):
                bad=bytearray(raw)
                bad[bit//8]^=1<<(bit%8)
                assert ack(bad,1,0) is None
    spi=(OUT.parent/'KDP8-R5'/BIN).read_bytes()
    assert sha256(spi).hexdigest()==SPI_SHA
    code,extra=source(spi)
    for addr,size in [(0xe7f600,396),(0xe7f800,420),(0xe7fa00,452),(0xe7fc00,492),(0xe7fe00,464)]:
        extra[addr]=extract_region(spi,2,addr,size)
    samples,_=read_record(ADC)
    # Use the same 28-frame dry delay. Vary only the block origin of the marker.
    delay,n,start=28,72,102
    commands=[(0,0xb6,0x70,127)]+[(1,*m) for m in session_frame(1,8192,65)]
    commands += [(i,0xb6,0x75,0x4d) for i in (26,36,52,68)]
    tag=expected_tag(8192,1)
    for kind,offset in [('valid',i) for i in range(4)]+[('no_marker',0),('bit_error',0)]:
        banks=bytearray()
        for block in range(n):
            for port in (0,1):
                for k in range(4):
                    t=start+4*block+k
                    a,b=samples[t][2:4],samples[t][:2]
                    ra,rb=samples[t-delay][2:4],samples[t-delay][:2]
                    if block>=40 and kind!='no_marker':
                        j=2*((k+offset)%4)
                        ra=(tag[j]<<8,(tag[j+1]^(kind=='bit_error'))<<8)
                    adc,returned=(b,ra) if port==0 else (a,rb)
                    banks+=pack('<4i',returned[0],adc[0],returned[1],adc[1])
        image=fixture(code,extra,None,asm,banks,delay,n,0,False,configured=True,
                      installed=True,gate_commands=commands,blocks=n)
        data=run_elf(args.sim,OPTIONS,image,n*192+400)
        count=unpack_from('<I',data,n*192+8)[0]
        fifo=data[n*192+16:n*192+16+count]
        success=kind=='valid' and offset==0
        phases=[2,3,3] if success else [2,2,2]
        assert fifo==b''.join(b'\0\x18'+dsp_reply(1,phase) for phase in phases),fifo.hex()
        output=[unpack_from('<48i',data,i*192) for i in range(40,n)]
        match=all(tuple(x & ~255 for x in frame[8:16])==frame[32::2] for frame in output)
        assert match==success
        print(kind,offset,phases,'Master copied:',match)


if __name__=='__main__':
    p=ArgumentParser()
    for k in ('sim','assembler','objcopy'):
        p.add_argument('--'+k,required=True)
    args=p.parse_args()
    with TemporaryDirectory() as tmp:
        check(args,lambda s:assemble(s,args.assembler,args.objcopy,Path(tmp)))
