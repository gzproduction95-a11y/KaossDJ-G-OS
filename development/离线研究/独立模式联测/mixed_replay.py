"""Mixed-width split and merge in Python, feeding an in-memory Blackfin RAM fixture."""
from aux_wire import send,match
from replay import (source,raw,loaded_ranges,extract_region,adapter,ADAPTER,TAP,CURSOR,BUF,
                    direct_jump,banks,N,route_returns,START,MARKER,load,assemble,ASM,OBJCOPY,
                    fixture,OPTIONS,run_elf,SIM,session_frame,split)
from struct import pack,unpack_from,pack_into
from tempfile import TemporaryDirectory
from pathlib import Path
from functools import lru_cache
from random import Random
RING=0x560000

@lru_cache(None)
def render(mute=-1,master=127,cue=0,enabled=True,delta=-1):
    image,extra=source(raw)
    for a,b in loaded_ranges(raw)[1]:
        if 0xe7f100<=a<0xe80000:extra[a]=extract_region(raw,2,a,b-a)
    image[0xffa00000]=bytearray(image[0xffa00000])
    image[0xffa00000][0x4fe2:0x4fe6]=direct_jump(TAP,ADAPTER)
    extra[ADAPTER]=adapter()
    # In this fixture the source is known digital for the whole window. Bypass
    # the A low-bit classifier, restoring P1 before native read at E9E910.
    hi=image[0xe80000]=bytearray(image[0xe80000])
    off=0x1e8e0
    assert hi[off:off+6]==direct_jump(0xe9e8e0,0xe7f268)+bytes(2)
    hi[off:off+6]=extract_region(raw,2,0xe7f268,2)+direct_jump(0xe9e8e2,0xe9e910)
    samples,_=banks(28,N,count=N,constant_gain=8192)
    route_returns(samples)
    for i in range(161,START*4):
        for ch in (0,1):
            pack_into('<i',samples,128*(i//4)+16*(i%4)+8*ch,MARKER[2*((i-1)%4)+ch]<<8)
    cmds=[(0,0xb6,0x70,127)]+[(1,*msg) for msg in session_frame(1,8192,65)]
    cmds += [(i,0xb6,0x75,0x4d) for i in (26,36,52)]
    controls=[b'\xb6\x75\x4d'+(b'\xb7\x57\x7f' if enabled else b''),
              b'\xb8\x57\x7f' if enabled else b'',b'\xb6\x75\x4d',b'']
    rng=Random(9191)
    hp=bytearray(N*32)
    for seq,ctrl in enumerate(controls):
        data=bytearray()
        for n in range(48):
            for c,width in enumerate((3,3,3,3,2,2)):
                v=rng.randrange(-2**(width*8-5),2**(width*8-5))
                if c==delta:v|=3
                elif delta>=0:v&=~3
                if c==mute:v=0
                data.extend(v.to_bytes(width,'little',signed=True))
        pcm,original=match(seq,*send(seq,data,ctrl))
        assert pcm==data and ctrl==original
        at=START+seq*12
        for i in range(0,len(original),3):cmds.append((at,*original[i:i+3]))
        for j in range(48):
            b=at+j//4; off=128*b+(j%4)*16
            for c in range(4):
                v=int.from_bytes(pcm[j*16+3*c:j*16+3*c+3],'little')
                pack_into('<I',samples,off+64*(c//2)+8*(c%2),v<<8)
            l,r=unpack_from('<hh',pcm,j*16+12)
            pack_into('<ii',hp,32*b+8*(j%4),l<<16,r<<16)
    extra[RING]=bytes(hp)
    stream=[(b,v,0,0) for b,*msg in cmds for v in msg]
    with TemporaryDirectory() as temp:
        def asm(content):
            if 'ready: ' in content:
                head=split(cue).split(f'R0={START} (Z);')[0]
                assert 'inactive' not in head
                head+=f"""{load('P0',CURSOR)} {load('P1',RING)}
R0=R7 << 5; R1=P1; R1=R0+R1; [P0]=R1;
"""
                content=content.replace('ready: ','ready: '+head)
            return assemble(content,ASM,OBJCOPY,Path(temp))
        elf=fixture(image,extra,None,asm,samples,28,N,0,enabled,configured=True,installed=True,
                    gate_commands=stream,blocks=N,master=master,serial_bytes=True,inspect=((0xff803b74,4),))
    opts=[x for x in OPTIONS if not x.startswith('--watch-cycles-break')]
    res=run_elf(SIM,opts+['--watch-cycles-break=100000000'],elf,N*192+404)
    assert unpack_from('<I',res,len(res)-4)[0]==(3 if enabled else 0)
    rows=[unpack_from('<48i',res,i*192) for i in range(START+16,START+46)]
    assert all(r[32::2]==tuple(x&~255 for x in r[:8]) for r in rows)
    return tuple(tuple(x for r in rows for x in r[s]) for s in
                 (slice(0,8),slice(8,16),slice(32,48,2),slice(33,48,2)))

def check(label="split-link host merge"):
    for fx in (False,True):
        full=render(enabled=fx)
        assert all(any(v) for v in full)
        silent=render(master=0,enabled=fx)
        assert not any(silent[1]) and silent[0]==full[0] and silent[2:]==full[2:]
        for c in range(6):
            y=render(mute=c,enabled=fx)
            if c<4:assert full[0]!=y[0] and full[2]!=y[2] and full[3]==y[3]
            else:assert full[:3]==y[:3] and full[3]!=y[3]
        for cue in (1,2,3):
            y=render(cue=cue,enabled=fx)
            assert full[:3]==y[:3] and full[3]!=y[3]
    assert render()[0]!=render(enabled=False)[0]
    base=render(delta=6,enabled=False)
    for c in range(4):
        q=render(delta=c,enabled=False)
        assert base[0]!=q[0] and base[2]!=q[2],c
    print('PASS',label,'-> DSP native MIDI decoder, FX, HP, Cue, pre-Master return and low two bits influence each deck channel',render.cache_info().misses)
if __name__=='__main__':check()
