"""Offline Blackfin → ARM UART → real EP0 → host test of a frozen trace."""
from argparse import ArgumentParser
from pathlib import Path
from struct import pack, pack_into, unpack_from
from tempfile import TemporaryDirectory
from check_dsp_master_runtime import source, fixture, run_elf, OPTIONS
from check_dsp_trace_observer import assemble
from check_dsp_master_block_gate import session_frame
from extract_dsp_region import extract_region
from build_r6 import build, STOCK, R5, R5_BIN
from check_master_usb_session import Session
from check_master_resident_startup import AUTO_DELAY, read_boot, ROOT
from check_ep0 import request
from master_monitor import CODE,INDEX,SIZES
from r6_monitor import Trace, RAW_PAGES, unpack_reply, marker, report_dsp


def check(args, asm):
    vsb,target,stage,_,dsp,sizes=build(asm)
    boot=read_boot(ROOT/"incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip")
    regions,extra=source(dsp)
    extra.update({a:extract_region(dsp,2,a,n) for a,n in sizes.items()})
    count=650
    blocks=[]
    for i in range(count):
        def pair(t, scale):
            return ((t*2053+29)%scale-10000, (t*8257+43)%scale-40000)
        bank=[]
        for port in (0,1):
            for j in range(4*i,4*i+4):
                a, b = pair(j+29,300001),pair(j+45,400009)
                ra,rb = pair(j+1,300001),pair(j+17,400009)
                analog, returned=(b,ra) if port==0 else (a,rb)
                bank.extend((returned[0],analog[0],returned[1],analog[1]))
        blocks.append(pack('<32i',*(v<<8 for v in bank)))
    commands=[(0,0xb6,0x70,127)]+[(1,*m) for m in session_frame(1,8192,65)]
    commands += [(i,0xb6,0x75,0x4d) for i in [26,40,*range(550,618)]]
    region=(0xacb860,68*26+128)
    image=fixture(regions,extra,None,asm,b''.join(blocks),28,count,0,False,configured=True,
                  installed=True,gate_commands=commands,blocks=count,inspect=(region,))
    out=run_elf(args.sim,OPTIONS,image,count*192+400+region[1])
    written=unpack_from('<I',out,count*192+8)[0]
    wire=out[-region[1]:]
    assert 68*26<=written<=len(commands[12:])*26,written
    replies=[wire[i+2:i+26] for i in range(0,written,26)]
    assert all(unpack_reply(reply) for reply in replies)
    print('DSP replies',len(replies),'phases',sorted({r[-1] for r in replies}))
    session=Session(STOCK.read_bytes()[256:],vsb[256:],boot,stage,delay=AUTO_DELAY,external_image=target)
    session.level(8192)
    session.stream(True)
    assert session.clock() or session.clock()
    trace=Trace()
    def read_page(i,size):
        return session.pipe.transfer(request(0xc0,CODE,i,INDEX,size))
    assert read_page(0,12)[:4]==b'KDR6'
    for reply in replies:
        session.link.feed(reply,2)
        raw=read_page(1,60)
        trace.feed(raw)
    assert trace.complete
    # The real ready response is unchanged, and extra packets cannot change it.
    assert unpack_from('<I',read_page(1,60),4)[0]==2
    snap=pack('<32I',*(trace.words[i] for i in range(1,33)))
    assert snap==blocks[538]
    assert report_dsp(trace)['markers']['A 主控回传'] is None
    assert unpack_reply(bytes([0])*24) is None
    gain_tag=[8192,8447]*3+[8192,74238]
    assert marker(gain_tag,1)['match'] and marker(gain_tag[2:]+gain_tag[:2],1)['rotations']==[1]
    for i in range(40,count):
        words=bytearray(blocks[i])
        for j,value in enumerate(gain_tag):
            pack_into('<i',words,8*j,value<<8)
        blocks[i]=bytes(words)
    old=(R5/R5_BIN).read_bytes()
    old_code,old_extra=source(old)
    old_extra.update({a:extract_region(old,2,a,n) for a,n in sizes.items()})
    def run(c,e):
        elf=fixture(c,e,None,asm,b''.join(blocks),28,count,0,False,configured=True,
                    installed=True,gate_commands=commands,blocks=count,inspect=(region,))
        return run_elf(args.sim,OPTIONS,elf,count*192+400+region[1])
    expected=run(old_code,old_extra)
    actual=run(regions,extra)
    assert expected[:count*192]==actual[:count*192], 'probe changed native audio'
    assert actual[548*192+32:548*192+64].strip(b'\0')
    # Check the marker was frozen and recovered even while the Master was active.
    live_count=unpack_from('<I',actual,count*192+8)[0]
    active=actual[-region[1]:]
    fragments=[unpack_reply(active[i+2:i+26]) for i in range(0,live_count,26)]
    collected={phase-80:word for phase,word in fragments if 80<=phase<=112}
    assert len(collected)==33 and collected[0]==1
    trace.words=collected
    assert report_dsp(trace)['markers']['A 主控回传']['match']
    assert 3 in {phase for phase,word in fragments}
    print('650-block R5 and R6 PCM identical with active Master bridging and probe transmission.')
    for i,(_,addr) in enumerate(RAW_PAGES,12):
        sample=bytes([i])*32
        session.cpu.mem_write(addr,sample)
        assert read_page(i,32)==sample
        assert read_page(i,31) is None and read_page(i,33) is None
    assert read_page(23,32) is None
    assert session.pipe.transfer(request(0x40,CODE,12,INDEX,0)) is None
    print('32 frozen DSP words plus all 11 bounded ARM/USB pages returned through native EP0.')


if __name__=='__main__':
    p=ArgumentParser()
    for arg in ('sim','assembler','objcopy'):
        p.add_argument('--'+arg,required=True)
    args=p.parse_args()
    with TemporaryDirectory() as tmp:
        check(args,lambda s:assemble(s,args.assembler,args.objcopy,Path(tmp)))
