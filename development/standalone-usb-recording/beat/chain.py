"""Use linked MCU's 4-channel DMA data as the DSP callback stimulus. Synthetic board timing."""
import check as m
from build import *
from check_duplex_dsp import (banks,source,route_returns,read_trace,session_frame,fixture,run_elf,
                              REGIONS,extract_region,OPTIONS,pack_into,unpack_from)
from check_ssi_tx_tag import decode
from check_dsp_trace_layout import loaded_ranges
from struct import unpack
import random
N=116

def transmit(mute):
    s=m.session()
    p,c=s.pipe,s.cpu
    seed=s.start();s.ack(seed,2);s.ack(seed,3)
    assert p.transfer(m.request(1,11,1,2))==b''
    m.choose(s,m.A);m.choose(s,m.B)
    c.mem_write(m.GAIN+2,pack('<hh',8192,8192))
    c.mem_write(m.RATE_REQUEST-1,b'\1')
    api,getter=0x01000600,0x01000700
    c.mem_write(0x01000054,pack('<I',api))
    c.mem_write(api+0x40,pack('<I',getter|1));c.mem_write(getter,b'\x70\x47')
    def mode(cpu,*_):cpu.reg_write(m.UC_ARM_REG_R0,0 if cpu.reg_read(m.UC_ARM_REG_R0)==channel else 3)
    c.hook_add(m.UC_HOOK_CODE,mode,begin=getter,end=getter)
    rng=random.Random(227)
    inputs=[];sent=[]
    for tick in range(38):
        if tick in (0,1,12,24,36):
            data=[tuple(0 if ch==mute else value for ch,value in enumerate(
                [rng.randrange(-500000,500001) for _ in range(4)])) for k in range(48)]
            inputs.extend(data)
            m.playback_packet(p,sum(data,()))
        channel,rx2,rx0,tx0,tx2=m.irq.DMA_BANKS[tick%2]
        for offset in [rx2,rx0]:c.mem_write(m.irq.STATE+offset,m.irq.ssi_words([4321,-4321]*4))
        p.service(m.irq.ISR)
        if tick<2:continue
        a,b=[decode(m.read(c,m.irq.STATE+k,32)) for k in (tx0,tx2)]
        for j in range(4):
            words=a[2*j:2*j+2]+b[2*j:2*j+2]
            x,y,d,e=inputs[len(sent)]
            expected=((x&~3)|j,(y&~3)|(j^3),d,e)
            assert tuple(z>>4 for z in words)==tuple(v&0xffffff for v in expected),(tick,words,expected)
            sent.append(tuple((z>>4)<<8 for z in words))
    return sent

def render(sent,fx=False,master=127,delta=0):
    source_adc=[]
    for i in range(4*N):
        change=delta if 64*4<=i<86*4 else 0
        a,b=620000+i*99+change,-130000-i*88+change
        source_adc.append(((a,-a),(b,-b)))
    samples,_=banks(28,N,adc_frames=source_adc,count=N,constant_gain=8192)
    route_returns(samples)
    for i in range(161,4*N):
        b,k=divmod(i,4)
        ptr=b*128+k*16
        for ch in range(2):
            pack_into('<I',samples,ptr+ch*8,(marker[2*((k-1)%4)+ch]<<8)&0xffffffff)
    for i,row in enumerate(sent):
        b,k=divmod(i,4)
        for ch,value in enumerate(row):
            pack_into('<I',samples,(60+b)*128+k*16+(ch//2)*64+(ch%2)*8,value)
    cmds=[(0,0xb6,0x70,127)]+[(1,*msg) for msg in session_frame(1,8192,65)]
    cmds+=[(b,0xb6,0x75,0x4d) for b in (26,36,52,66,94)]
    elf=fixture(image,extra,None,asm,samples,28,N,3 if fx else 0,fx,configured=True,installed=True,
                gate_commands=cmds,blocks=N,master=master)
    opts=[x for x in OPTIONS if not x.startswith('--watch-cycles-break')]
    raw=run_elf(SIM,[*opts,'--watch-cycles-break=100000000'],elf,N*192+400)
    rows=[unpack_from('<48i',raw,i*192) for i in range(76,86)]
    assert all(row[32::2]==tuple(x&~255 for x in row[:8]) for row in rows),(rows[0][:8],rows[0][32::2])
    assert any(any(row[8:16]) for row in rows)==bool(master)
    return tuple(row[:8] for row in rows)

if __name__=='__main__':
    m.vsb,m.target,m.stage,m.boot,m.entries=build()
    print(sha256(m.vsb).hexdigest(),sha256(m.target).hexdigest())
    image,extra=source(m.target)
    for a,b in loaded_ranges(m.target)[1]:
        if 0xe7f100<=a<0xe80000:extra[a]=extract_region(m.target,2,a,b-a)
    marker=read_trace()
    with TemporaryDirectory() as temp:
        def asm(code):return blackfin(code,ASM,OBJCOPY,Path(temp))
        audio=transmit(-1)
        clean=render(audio)
        assert any(any(group) for group in clean)
        for mute in range(4):
            assert render(transmit(mute))!=clean,mute
        print('PASS actual linked MCU -> two TX banks -> modeled board -> DSP, each of USB 1/2/3/4 affects pre-master')
        assert render(audio,delta=250000)==clean
        fx=render(audio,True)
        assert fx!=clean and render(audio,True,0)==fx
        print('PASS both RCA substituted, Tremolo contributes, Master=0 silences post and preserves digital return')
