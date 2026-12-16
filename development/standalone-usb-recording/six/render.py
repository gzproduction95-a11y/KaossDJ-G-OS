from side import side,asm as assembler,img
from build import *
from check_duplex_dsp import (banks,source,route_returns,read_trace,session_frame,fixture,run_elf,
                              REGIONS,extract_region,OPTIONS,pack_into,unpack_from)
from check_dsp_trace_layout import loaded_ranges
from check_dsp_master_runtime import read_block,load
from source_vectors import frames
from functools import lru_cache
marker=read_trace()
def carrier(j,f,mask=3):
 l,r,a,b,x,y=f
 def top(v):return (v&65535)<<16
 def word(h):return h&65535
 return ((top(l if mask&1 else 8192) | ((word(x)>>8&252)|j)<<8),
         (top(r if mask&1 else 8192) | ((word(y)>>8&252)|(j^(2 if mask&1 else 1)))<<8),
         top(a)|(word(x)>>2&255)<<8,top(b)|(word(y)>>2&255)<<8)

@lru_cache(None)
def make_image():
 return side(img,assembler)
def render(sent,fx=False,master=127,delta=0,cues=0,raw=None,probe=False,meter=False):
    N=68+len(sent)//4
    if raw is None:raw=make_image()
    image,extra=source(raw)
    for a,b in loaded_ranges(raw)[1]:
        if 0xe7f100<=a<0xe80000:extra[a]=extract_region(raw,2,a,b-a)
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
    cmds+=[(b,0xb6,0x75,0x4d) for b in (26,36,52,66,94) if b<N]
    if meter:
        cmds.extend([(12,0xb6,0x78,0x52),(80,0xb6,0x78,0x53)])
        cmds.sort(key=lambda a:a[0])
    with TemporaryDirectory() as tmp:
        def asm(code):
            if 'ready: ' in code:
                if probe:code=code.replace('R7+=1;',read_block('P0',0xe7f308,32)+'R7+=1;')
                code=code.replace('ready: ','''ready:
'''+load('P0',0xff803c98)+load('R0',0x7fffffff)+f"""
R1=0;
[P0]={'R0' if cues&1 else 'R1'}; [P0+4]={'R0' if cues&2 else 'R1'};
[P0+8]=R0; [P0+12]=R1; [P0+16]=R0; [P0+20]=R0;
""")
            return blackfin(code,ASM,OBJCOPY,Path(tmp))
        elf=fixture(image,extra,None,asm,samples,28,N,3 if fx else 0,fx,configured=True,installed=True,gate_commands=cmds,blocks=N,master=master)
    opts=[x for x in OPTIONS if not x.startswith('--watch-cycles-break')]
    sz=224 if probe else 192
    out=run_elf(SIM,[*opts,'--watch-cycles-break=100000000'],elf,N*sz+400)
    rows=[unpack_from('<%di'%(sz//4),out,i*sz) for i in range(N)]
    return rows

def buses(rows):
    rows=rows[67:-10]
    assert all(tuple(r[32:48:2])==tuple(x&~255 for x in r[:8]) for r in rows)
    return tuple(tuple(x for r in rows for x in r[s]) for s in (slice(8),slice(8,16),slice(32,48,2),slice(33,48,2)))

def verify():
    def test(mute=-1,mask=3,**kw):
        fs=frames(mute)
        sent=[carrier(n%4,f,mask) for n,f in enumerate(fs)]
        rows=render(sent,probe=True,**kw)
        assert [x for r in rows[60:108] for x in r[48:]]==[(x&~3)<<16 for f in fs for x in f[4:]],rows[60][48:]
        assert all(not any(r[48:]) for r in rows[:60]+rows[108:])
        return buses(rows)
    for mask in [3,2]:
      for fx in (False,True):
        full=test(mask=mask,fx=fx)
        assert all(any(x) for x in full)
        for mute in range(6):
            changed=test(mute,mask=mask,fx=fx)
            if mute<4:
                assert (changed[0]!=full[0])==(mute>=2 or mask==3) and changed[3]==full[3],mute
            else:
                assert changed[:3]==full[:3] and changed[3]!=full[3],mute
                keep=1-(mute-4)
                assert changed[3][keep::2]==full[3][keep::2]
        for cues in range(1,4):
            on=test(mask=mask,fx=fx,cues=cues)
            assert on[:3]==full[:3] and on[3]!=full[3]
        zero=test(mask=mask,fx=fx,master=0)
        assert not any(zero[1]) and zero[0]==full[0] and zero[2:]==full[2:]
        print('PASS dual bank, A mask',mask,'FX',fx)
if __name__=='__main__':verify()
