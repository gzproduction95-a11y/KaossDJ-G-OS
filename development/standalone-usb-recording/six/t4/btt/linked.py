"""Check T4 image adaptation at the actual four-frame ABI, before the factory mixer."""
import render as r
from test_btt import *
from storage.layout import link,LOW,HIGH,OLD
from unittest.mock import patch

def image():
    trial=bytearray(OLD)
    code=dsp(trial)
    return link(trial,{BASE:code,CTX:10112})

def region(raw):
    assert extract_region(raw,2,0xe9e938,4)==call(0xe9e938,BASE+0x60)
    assert extract_region(raw,2,0xe7f49e,4)==direct_jump(0xe7f49e,BASE)
    assert extract_region(raw,2,CTX,10112)==bytes(10112)
    return extract_region(raw,2,BASE,len(blob()))

def snapshot(code,source=0x52,n=35245):
    program=harness([source],blocks=n)
    j=program.rindex(pack('<HH',0x6000,HALT))
    assert not any(program[j+4:])
    program=program[:j]+asm(f""".text
 {load('P0',CTX)}
 P1=10112 (X);
 LSETUP(rd,wr) LC0=P1;
rd: R0=B[P0++] (Z);
wr: OUTC R0;
 R0=0; .short {HALT}
""")
    elf=make_elf([('.text',ENTRY,program),('.btt',BASE,code),('.gate',GATE,bytes(4)),
                  ('.ctx',CTX,bytes(10112)),('.pcm',0x100000,inputs((24,64,184,307)))])
    opts=[x for x in OPTIONS if not x.startswith('--watch-cycles-break')]+['--watch-cycles-break=150000000']
    raw=run_elf(SIM,opts,elf,n+133+10112)
    ctx=raw[-10112:]
    assert struct.unpack_from('<I',ctx,2880+32)==(n,)
    return ctx

def render(raw,src,mode=6,fx=False,ctx=None,end=None,play=True):
    extra=[]
    orig=r.fixture;run=r.run_elf
    def shim(img,ext,overlay,assembler,*args,**kw):
        for a,b in r.loaded_ranges(raw)[1]:
            if LOW<=a<HIGH:ext[a]=extract_region(raw,2,a,b-a)
        cmd=kw['gate_commands']
        if not play:cmd=cmd[:1]
        if ctx is not None:
            a=next(a for a in ext if a<=CTX and a+len(ext[a])>=CTX+len(ctx))
            s=bytearray(ext[a])
            s[CTX-a:CTX-a+len(ctx)]=ctx
            ext[a]=bytes(s)
            a=next(a for a in ext if a<=GATE and a+len(ext[a])>=GATE+4)
            s=bytearray(ext[a])
            pack_into('<I',s,GATE-a,0x52+src)
            ext[a]=bytes(s)
        elif src is not None:
            cmd.append((0,0xb6,0x78,0x52+src))
        if end is not None:cmd.append((end,0xb6,0x78,0x56))
        kw['serial_bytes']=True
        kw['gate_commands']=[(n,byte,0,0) for n,*ev in sorted(cmd,key=lambda a:a[0]) for byte in ev]
        kw['inspect']=((GATE,4),(CTRL,64),(CTX+0xbc0,512))
        return orig(img,ext,overlay,assembler,*args,**kw)
    def reader(sim,opts,elf,size):
        b=run(sim,opts,elf,size+580)
        extra.extend(struct.unpack('<17I256h',b[size:]))
        return b[:size]
    if src is None:src_mask=3
    else:src_mask=(3 if src>=2 else 0)
    fs=r.frames(-1)
    if mode==6:
        sent=[r.carrier(i%4,f,src_mask) for i,f in enumerate(fs)]
    else:
        sent=[tuple(((x&65535)<<16)|(((i%4)^(3 if j==1 else 0))<<8) for j,x in enumerate(f[:4])) for i,f in enumerate(fs)]
    with patch.object(r,'fixture',shim),patch.object(r,'run_elf',reader):
        rows=r.render(sent,fx=fx,raw=raw,cues=3)
    return rows,extra[:17],extra[17:]

def verify(raw):
    code=region(raw)
    for mode in (4,6):
      for play in (True,False):
       for fx in (False,True):
        for source in range(4 if play else 2):
            rows,ctl,ring=render(raw,source,mode,fx,play=play)
            assert ctl[0]==0x52+source and ctl[4]==116,ctl
            ref,_,_=render(raw,source,mode,fx,end=0,play=play)
            assert rows==ref
            for b in range(60,108):
                if source<2:
                    f=[(620000+i*99 if source==0 else -130000-i*88) for i in range(4*b,4*b+4)]
                    x=sum(a>>8 for a in f);y=sum((-a)>>8 for a in f)
                else:
                    f=r.frames(-1)[(b-60)*4:(b-59)*4]
                    x,y=map(sum,zip(*(q[2*(source-2):2*(source-1)] for q in f)))
                z=(x if abs(x)>=abs(y) else y)//4
                assert z==ring[b],(source,mode,fx,b,z,ring[b])
        print('PASS serial UART, effect',fx,'channels',mode,'session',play,'pre-FX selected samples and complete banks',flush=True)
    rows,ctl,ring=render(raw,1,6,True,end=80)
    assert ctl[0]==0 and ctl[4]==80,ctl
    ctx=snapshot(code)
    rows,ctl,ring=render(raw,0,6,True,ctx=ctx)
    ref,_,_=render(raw,0,6,True,end=0)
    assert r.buses(rows)==r.buses(ref)
    assert ctl[8]==8998,ctl
    for n,row in enumerate(rows):
        for j in range(4):
            x,y=row[16+4*j:19+4*j:2]
            v,w=ref[n][16+4*j:19+4*j:2]
            assert ((x^v)|(y^w))&~0xf00==0
            if 69<=n<101:
                assert ((x>>8&15)<<4)|(y>>8&15)==struct.pack('>HH',8998,8998^0xa55a)[(n-69)%4]
            else:
                assert (x,y)==(v,w)
    print('PASS near 3s scoring window: route, original mixer, 32 repeated packets and exact Cue/Master/USB',flush=True)
    return rows
if __name__=='__main__':
    raw=image() if len(sys.argv)==1 else Path(sys.argv[1]).read_bytes()
    print('DSP',sha256(raw).hexdigest())
    verify(raw)
