"""Offline target execution. Never opens a USB connection."""
from pathlib import Path
from tempfile import TemporaryDirectory
from struct import pack,unpack,unpack_from
import os,sys,subprocess
import integrate as i
from side import asm
from envlab import SIM, ASM, OBJCOPY
from inspect_live import raw
from extract_dsp_region import extract_region
import check_dual_realtime as d
from check_dual_factory import make_input
fx=d.fx; C=d.dsp; load=i.load
fx.SUPPORTED_STOCK+=(37,)
engine=fx.Engine(SIM,ASM,OBJCOPY)

def sections(binfile=None):
    data=bytearray(raw)
    payload=i.dsp(data)
    entry=i.layout(raw)[1]
    if binfile is not None:
        data=binfile if isinstance(binfile,bytes) else Path(binfile).read_bytes()
        assert extract_region(data,2,i.BASE,len(payload))==payload
    image={a:bytearray(extract_region(data,2,a,len(b))) for a,b in engine.fixture.sections.items()}
    image[i.BASE]=bytearray(payload)
    return image,entry

def model(put):
    """Replace the two hardware transfers by the same synchronous MDMA
    model used for the independent factory oracle, in the copied prefix."""
    for addr,target,size in ((0xffa0340e,0x51000,0x14),(0xffa034ae,0x51040,0x20)):
        site=i.BASE+32+addr-i.MIX
        put(site,fx.branch_to_fixture(site,target,size))

def run(image,code,limit=300_000_000):
    elf=C.make_elf([('.entry',C.ENTRY,code),('.mdma',0x51000,engine.dma)]+[(f'.a{a:x}',a,b) for a,b in image.items()])
    opts=C.SIM_OPTIONS[:-1]+(f"--watch-cycles-break={limit}", "--memory-region=0xffc00000,0x10000")
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/'test.elf';path.write_bytes(elf)
        result=subprocess.run([SIM,*opts,str(path)],capture_output=True,timeout=360)
    assert not result.returncode, (result.returncode,len(result.stdout),result.stdout[:80].hex(),result.stderr[-600:])
    return result.stdout

def config():
    return C.constant(14,C.STACK-128)+C.call(0xad517c)+C.call(0xadebda)+C.call(0xffa09db0,12000)

def trial(frames=512, warm=0, arm=1, touch=True, first=(52,(106,116),127),
          second=(75,(95,32),127), event=None, after=None, binfile=None, hold=False):
    image,entry=sections(binfile)
    put=d.prepare_graph(image,48000)
    model(put)
    if hold:put(fx.WORK+1,b"\x01")
    def render(start,n):
        return C.constant(0,start*8+0x100000)+C.constant(1,n)+C.constant(2,0x4000000+start*16)+C.call(0x50000)
    def dump(n):
        return asm(f""".text
{load('P1',0x4000000)} {load('P0',n*16)}
LSETUP(rd,wr) LC0=P0;
rd: R0=B[P1++] (Z);
wr: OUTC R0;
""")
    data=make_input(frames+warm)
    image[0x100000]=data
    code=config()+d.preset(engine,*first)
    if warm:code+=render(0,warm)
    if not touch:
        code+=C.constant(0,516*first[1][0])+C.constant(1,516*first[1][1])+C.constant(2,0)+C.call(0xade58e)
    code+=C.readout(((i.BASE,16),(0xff900098,4),(0xff800b04,8),(0xff801d94,8),(0xff900e88,8)))
    code+=fx.absolute_write(i.BASE,arm)+d.preset(engine,*second)
    code+=C.readout(((i.BASE,16),(0xff900098,4),(i.A+0xb04,8),(i.A+0x1d94,8),(i.W+0xe88,8)))
    if event:
        at,x,y,p=event
        code+=render(warm,at)+C.constant(0,516*x)+C.constant(1,516*y)+C.constant(2,p)+C.call(0xade58e)
        code+=render(warm+at,frames-at)
    else:code+=render(warm,frames)
    code+=dump(frames+warm)
    if after:
        code+=d.preset(engine,*after)+C.readout(((i.BASE,16),))+render(0,frames)+dump(frames)
    code+=C.halfwords(0x6000,C.HALT)
    image[0x50000]=asm(f"""
.text
LINK 0;
[--SP]=(R7:4,P5:3);
SP+=-12;
P3=R0; R7=R1; P4=R2;
{load('P5',0xff800908)}
frame:
R0=[P3++]; R1=[P3++]; [P5]=R0; [P5+4]=R1;
{load('R0',0xff800720)}
{load('R1',0xff9000e8)}
{load('P1',entry[14])}
CALL (P1);
{load('P0',i.BASE)}
R0=[P0+16]; R1=[P0+20]; [P4++]=R0; [P4++]=R1;
R0=[P5+16]; R1=[P5+20]; [P4++]=R0; [P4++]=R1;
R7+=-1; CC=R7==0; IF !CC JUMP frame;
SP+=12;
(R7:4,P5:3)=[SP++];
UNLINK;
RTS;
""")
    out=run(image,code,150000000+(warm+frames*(1+bool(after)))*16000)
    active=bool(arm and (hold or touch) and first[0]==52 and second[0]==75)
    fields=unpack_from('<22I',out)
    assert fields[:4]==(0,0,first[0],0) and fields[11:15]==(0,int(active),second[0],0), tuple(map(hex,fields))
    if active:
        assert tuple(x-i.ORIGINAL_TAIL+i.TAIL for x in fields[5:11])==fields[16:22],tuple(map(hex,fields))
    def decode(buf,off):return b''.join(buf[j+off:j+off+8] for j in range(0,len(buf),16))
    pcm=out[88:88+(frames+warm)*16]
    def oracle(cfg,src,action=None):
        args={}
        if action:
            at,x,y,p=action
            args={'change':(at,x,y)} if p else {'release_at':at}
        return engine.run(engine.preset(cfg[0]),src,xy=cfg[1],depth=cfg[2],rate=48000,standalone_init=True,**args).pcm
    def eq(name,actual,expected):
        if actual!=expected:
            k=next((j for j,(a,b) in enumerate(zip(actual,expected)) if a!=b),min(len(expected),len(actual)))&~7
            raise AssertionError((name,k//8,actual[k:k+32].hex(),expected[k:k+32].hex()))
    inp=data[warm*8:]
    def warm_oracle():
        # A normal program switch retains mixer, ramp, and filter state.
        # Recreate the exact same sequence on an unmodified engine,
        # feeding stage one's reference PCM only after the switch.
        g={a:bytearray(x) for a,x in engine.fixture.sections.items()}
        config_put=d.prepare_graph(g,48000)
        if hold:config_put(fx.WORK+1,b"\x01")
        g[0x50000]=asm(f""".text
LINK 0;
[--SP]=(R7:4,P5:3);
SP+=-12;
P3=R0; R7=R1; P4=R2;
{load('P5',0xff800908)}
frame:
R0=[P3++]; R1=[P3++]; [P5]=R0; [P5+4]=R1;
{load('R0',0xff800720)}
{load('R1',0xff9000e8)}
{load('P1',i.MIX)}
CALL (P1);
P4+=8; R0=[P5+16]; R1=[P5+20]; [P4++]=R0; [P4++]=R1;
R7+=-1; CC=R7==0; IF !CC JUMP frame;
SP+=12;
(R7:4,P5:3)=[SP++];
UNLINK;
RTS;
""")
        g[0x100000]=data[:warm*8]+inp
        c=config()+d.preset(engine,*first)
        if warm:c+=render(0,warm)
        if not touch:c+=C.constant(0,516*first[1][0])+C.constant(1,516*first[1][1])+C.constant(2,0)+C.call(0xade58e)
        c+=d.preset(engine,*second)
        if event:
            at,x,y,p=event
            c+=render(warm,at)+C.constant(0,516*x)+C.constant(1,516*y)+C.constant(2,p)+C.call(0xade58e)
            c+=render(warm+at,frames-at)
        else:c+=render(warm,frames)
        c+=dump(frames+warm)
        if after:
            g[0x2000000]=data[:frames*8]
            c+=d.preset(engine,*after)+C.constant(0,0x2000000)+C.constant(1,frames)+C.constant(2,0x4000000)+C.call(0x50000)+dump(frames)
        c+=C.halfwords(0x6000,C.HALT)
        return decode(run(g,c,150000000+(warm+frames*(1+bool(after)))*16000),8)[warm*8:]
    if active:
        stage1=oracle(first,data)
        if warm:eq('warm',decode(pcm[:16*warm],8),stage1[:warm*8])
        inp=stage1[warm*8:]
        eq('first',decode(pcm[16*warm:],0),inp)
    ref=warm_oracle() if warm or after or hold else oracle(second,inp,event)
    eq('second',decode(pcm[16*warm:],8),ref[:frames*8])
    if after:
        tail=out[88+len(pcm):]
        assert unpack_from('<4I',tail)==(0,0,after[0],0)
        restored=decode(tail[16:],8)
        eq('restored',restored,ref[frames*8:])
    print('PASS','frames',frames,'warm',warm,'arm',arm,'touch',touch,'Hold',hold,'stages',first,second,'event',event,'after',after)
if __name__=='__main__':
    trial()
