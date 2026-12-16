"""T4 BF527 -> native UART frame -> ARM receiver and EP0 -> exact host decoder."""
from validate import *
from struct import unpack,unpack_from,pack_into
from check_r9_dsp_probe import FIFO
from r6_monitor import unpack_reply
from side import asm
from envlab import SIM
def bench(raw,on):
    n=410
    adc=[((500000+i*97,-310011+i),(121221+i*67,-600000-i*7)) for i in range(4*n)]
    data,_=rt.banks(28,n,adc_frames=adc,count=n,constant_gain=8192)
    render.route_returns(data)
    for i in range(161,4*n):
        b,k=divmod(i,4)
        for j in range(2):
            pack_into('<I',data,128*b+16*k+j*8,(render.marker[2*((k-1)%4)+j]<<8)&0xffffffff)
    cmds=[(0,0xb6,0x70,127)]+[(1,*msg) for msg in render.session_frame(1,8192,65)]
    cmds+=[(b,0xb6,0x75,0x4d) for b in (26,36,52,66,94)]
    if on:cmds+=[(96,0xb6,0x78,0x7f)]
    cmds+=[(b,0xb6,0x75,0x4d) for b in range(226,406)]
    image,ext=rt.source(raw)
    elf=rt.fixture(image,ext,None,asm,data,28,n,3,True,configured=True,installed=True,
                   gate_commands=cmds,blocks=n,inspect=(FIFO,(STATE,384)))
    opts=[x for x in rt.OPTIONS if not x.startswith('--watch-cycles-break')]
    raw=rt.run_elf(SIM,[*opts,'--watch-cycles-break=110000000'],elf,n*192+400+FIFO[1]+384)
    count=unpack_from('<I',raw,n*192+8)[0]
    frozen=raw[-384:]
    print('DSP headers',unpack_from('<8I',frozen),'uart',count)
    packets=raw[n*192+400:n*192+400+count]
    assert count%26==0
    messages=[packets[k+2:k+26] for k in range(0,count,26)]
    replies=[unpack_reply(x) for x in messages]
    assert all(replies)
    print('replies',replies[:11],replies[-4:])
    if on:
        items={(p-33 if p<64 else p-39):v for p,v in replies if p>=33}
        assert len(items)==89 and items[0]==1
        assert pack('<88I',*(items[i] for i in range(1,89)))==frozen[32:]
        assert 0<items[2]<43008
        snap=unpack_from('<48I',raw,223*192)
        assert tuple(items[i] for i in range(19,35))==snap[:16]
        assert tuple(items[i] for i in range(35,43))==snap[32::2]
        assert tuple(items[i] for i in range(59,67))==snap[33::2]
        assert frozen[40:72]==data[223*128:223*128+32]
        assert frozen[72:104]==data[223*128+64:223*128+96]
        print('PASS synchronized snapshot, all 89 identifiers, original stereo, pre/post Master and actual TX')
    else:assert not any(p>=33 for p,_ in replies)
    return raw[:n*192],messages
def host(messages):
    from t4_reader import collect,decode
    s=m.session()
    seed=s.start();assert seed==1
    s.ack(seed,2);s.ack(seed,3)
    def get(page):return s.pipe.transfer(m.request(0xc0,0xe7,page,0x3400,40))
    def supply():
        for packet in messages:
            s.link.feed(packet,2)
            assert m.word(s.cpu,m.CONTEXT+4)==3
            yield get(2)
    snapshot=collect(supply())
    assert len(snapshot)==89
    result=decode(snapshot)
    assert result['generation']==1
    print('PASS native UART into ARM, EP0 export, host decode',result['cycles'])
def main():
    scope()
    quiet,_=bench(m.target,False)
    active,messages=bench(m.target,True)
    assert active==quiet
    print('PASS on-demand monitor, 410 blocks identical to probe off')
    host(messages)
if __name__=='__main__':main()
