"""Run actual T4 control/voice paths inside the Standalone serial audio fixture.

The only substitutes are hardware DMA, peripherals, OS waiting and the
fixture's externally supplied commands.  Each stage is compared against a
separate execution of the unmodified five-slot factory processor.
"""
from unittest.mock import patch
from pathlib import Path
from struct import pack, unpack_from
from hashlib import sha256
import sys,subprocess
from tempfile import TemporaryDirectory
from verify_fx import i,C,engine,d,fx,model,load,raw,asm
from btt import integrate as btt
from storage.layout import link
import render as r
import check_dsp_master_runtime as rt
from check_dsp_trace_layout import loaded_ranges
from extract_dsp_region import extract_region

def dev_image():
    # No file created. Callers may pass the final linked BIN instead.
    data=bytearray(raw)
    payload=i.dsp(data)
    tempo=btt.dsp(data)
    return link(data,{i.BASE:payload,btt.BASE:tempo,btt.CTX:10112})

def uart(value):
    return fx.absolute_write(0x83008,value)+C.constant(0,0xff803c10)+C.constant(1,0x83000)+C.call(0xe9df02)

def select(stage):
    # Actual C6, event allocation and foreground dispatch. The simulated
    # scheduler gives us a fixed slot, no sleeps, and explicitly pumps
    # program events in order after the matching queue write.
    number,(x,y),depth=stage
    return (uart(0xc6+((number-1)<<8))+C.call(0xffa0af9a,0xe94130)+(uart(0x646eb6) if number==75 else b'')+C.call(0xb05ebe,0x88400)
            +engine.bind_factory(engine.preset(number))
            +C.constant(0,516*x)+C.constant(1,516*y)+C.constant(2,65535)
            +C.call(0xade58e)+C.call(0xade4aa,depth))

def live(data,blocks=168,master=127,cues=3,mode=6,mute=-1,route=3,arm=True,
         metering=0,compare=False,xx=106,yy=116,depth=127,probe=False, warm=0):
    entries=i.layout(raw)[1]
    body=i.dsp(bytearray(raw))
    assert extract_region(data,2,i.BASE,len(body))==body
    p1=(52,(xx,yy),depth); p2=(75,(95,32),127)
    setup=C.call(0xffa09db0,12000)+select(p1)
    if arm:setup+=uart(0x7e78b6)
    setup+=select(p2)
    if metering:setup+=uart(0x78b6+(metering<<16))
    if warm:
        assert metering==0x54 and 0<warm<48000
        setup+=C.call(0x89000)
    if probe:setup+=uart(0x7f78b6)+uart(0x7f78b6)
    originit=rt.initialize
    origcall=rt.call
    origelf=rt.make_elf
    origfixture=r.fixture
    trace=0x4100000
    ptr=0x85500
    wrapper=0x85000
    def initialize(image,*args):
        low,code,regions=originit(image,*args)
        regions[0xffa00000]=bytearray(image[0xffa00000])
        return low,code,regions
    def setup_call(addr,*args):
        b=origcall(addr,*args)
        return setup+b if addr==rt.BATCH else b
    def fixture(image,ext,overlay,assembler,*args,**kw):
        def emit(src):
            if 'ready: ' in src:
                target=r.load('P1',0xe9eb4e)+' CALL(P1);'
                assert src.count(target)==1
                src=src.replace(target,f'''R2=SYSCFG; BITSET(R2,1); SYSCFG=R2;
R2=CYCLES; [--SP]=R2;
{target}
R1=CYCLES; R2=[SP++]; R1=R1-R2;
.rept 4
OUTC R1; R1>>=8;
.endr
{r.load('P0',ptr)}
P0=[P0]; P0+=-64;
.rept 64
R0=B[P0++] (Z); OUTC R0;
.endr
''')
            return assembler(src)
        for a,z in loaded_ranges(data)[1]:
            if 0xe78000<=a<0xe7f100:
                ext[a]=extract_region(data,2,a,z-a)
        kw['inspect']=((ptr,4),(i.BASE,16),(btt.CTRL+32,4),(0xe7aa00,384),(btt.CTRL+28,4))
        a=list(args)
        a[3]=route
        return origfixture(image,ext,overlay,emit,*a,**kw)
    def prepare(items):
        byaddr={a:bytearray(b) for _,a,b in items}
        assert len(byaddr)==len(items)
        # Linker's chunk boundaries need not align with fixture MDMA spans.
        chunks={a:byaddr.pop(a) for a in list(byaddr) if 0xe78000<=a<0xe7f100}
        region=bytearray(0x7100)
        for a,b in chunks.items():region[a-0xe78000:a-0xe78000+len(b)]=b
        byaddr[0xe78000]=region
        put=d.prepare_graph(byaddr,48000)
        model(put)
        # No emulated OS threads. Stub scheduling, not the parser, queue
        # marshalling, debounce, loader, controls or graph.
        for addr in (0xffa0ae46,0xffa07eac,0xffa0806a,0xffa07d70,0xffa0aee4):
            put(addr,C.halfwords(0x6000,0x0010))
        put(0xff803db0,pack('<I',1))

        put(C.OBJECT+16,pack('<3I',i.DATA+0x720,i.WORK+0xe8,i.DATA+0x908))
        for addr in i.ROUTES:
            assert extract_region(data,2,addr,8)==C.constant(9,entries[14])
            put(addr,C.constant(9,wrapper))
        if warm:
            # Replay all preceding PCM through the deployed T4 frontend
            # and streaming kernel. No artificial score or FFT state.
            with (btt.REF/'build/samples.pcm').open('rb') as f:
                f.seek(24*96000)
                byaddr[0x2000000]=f.read(2*warm)
            byaddr[0x89000]=asm(f""".text
LINK 0;
[--SP]=(R7:4,P5:3);
SP+=-12;
{load('R7',warm)}
{load('P4',btt.BASE+0x60)}
{load('P0',0x91000)}
{load('P1',0x91100)}
{load('P2',0x91200)}
{load('P5',0x2000000)}
next:
 R0=W[P5++] (X); R0<<=16; R1=0;
 .rept 4
 [P2++]=R0; [P2++]=R1; [P2++]=R0; [P2++]=R1;
 .endr
 P2+=-64;
 P3=0; CALL(P4);
 P3+=16; P1+=16; P2+=16; P0+=16; CALL(P4);
 P3+=16; P1+=16; P2+=16; P0+=16; CALL(P4);
 P3+=16; P1+=16; P2+=16; P0+=16; CALL(P4);
 P1+=-48; P2+=-48; P0+=-48;
 R7+=-1; CC=R7==0; IF !CC JUMP next;
SP+=12;
(R7:4,P5:3)=[SP++];
UNLINK;
RTS;
""")
        byaddr[wrapper]=asm(f""".text
LINK 12;
{load('P0',ptr)}
{load('P1',0xff800908)}
P2=[P0];
R2=[P1]; R3=[P1+4]; [P2++]=R2; [P2++]=R3; [P0]=P2;
{load('P1',entries[14])}
CALL(P1);
{load('P0',ptr)}
{load('P1',i.BASE)}
P2=[P0];
R2=[P1+16]; R3=[P1+20]; [P2++]=R2; [P2++]=R3; [P0]=P2;
UNLINK;
RTS;
""")
        byaddr[ptr]=pack('<I',trace)
        byaddr[0x51000]=engine.dma
        starts=sorted(byaddr)
        for a,b in zip(starts,starts[1:]):assert a+len(byaddr[a])<=b,(hex(a),hex(b))
        return origelf([(f'.i{a:x}',a,b) for a,b in byaddr.items()])
    cycles=[]; src=bytearray(); first=bytearray()
    def read(sim,opts,elf,size):
        with TemporaryDirectory() as tmp:
            f=Path(tmp)/'target.elf'; f.write_bytes(elf)
            result=subprocess.run([sim,*opts[:-1],f'--watch-cycles-break={150000000+blocks*65000+warm*4000}',f],
                                  capture_output=True,timeout=480)
        out=result.stdout
        assert not result.returncode and len(out)==size+blocks*68+412,(result.returncode,len(out),size,result.stderr[-300:])
        end,cmd,active,preset,busy,meter=unpack_from('<6I',out,len(out)-412)
        assert (end,cmd,active,preset,busy)==(trace+blocks*64,0,int(arm),75,0),(hex(end),cmd,active,preset,busy)
        if metering: assert meter==min(blocks+warm,47347),(meter,blocks,warm)
        snap=unpack_from('<96I',out,len(out)-388)
        assert snap[0]==int(probe) and snap[1]==0,snap[:8]
        if probe:
            assert snap[8]==1 and snap[9]>0 and snap[75]==int(arm) and snap[76]==75,(snap[:10],snap[74:82])
            assert any(snap[78:82]),snap[74:82]
            print('snapshot',snap[:10],snap[74:82])
        if warm:
            bpm=unpack_from('<I',out,len(out)-4)[0]
            print('warm',warm,'bpm100',bpm)
            assert bpm==(8998 if warm<36000 else 9001)
        clean=bytearray()
        for n in range(blocks):
            row=out[n*260:n*260+260]; cycles.append(unpack_from('<I',row)[0])
            for k in range(4):
                pos=4+k*16
                src.extend(row[pos:pos+8]); first.extend(row[pos+8:pos+16])
            clean.extend(row[68:])
        clean.extend(out[blocks*260:-412])
        return bytes(clean)
    fs=r.frames(mute)
    sent=[r.carrier(n%4,fs[n%len(fs)],3) for n in range(4*(blocks-68))]
    if mode==4:
        sent=[tuple(((x&65535)<<16)|(((n%4)^(3 if j==1 else 0))<<8) for j,x in enumerate(fs[n%len(fs)][:4])) for n in range(4*(blocks-68))]
    with patch.multiple(rt,initialize=initialize,call=setup_call,make_elf=prepare,BATCH=0x80000,
                INPUT=0x1000000,UART_INPUT=0x82000,UART_OBJECT=0x83000,PREPARE_HISTORY=0x81000),patch.multiple(r,fixture=fixture,run_elf=read):
        rows=r.render(sent,raw=data,fx=True,master=master,cues=cues)
    output=b''.join(pack('<8i',*row[:8]) for row in rows)
    assert max(cycles)<43008,(max(cycles),cycles.index(max(cycles)))
    buses=r.buses(rows)
    assert any(output) and bool(any(src))==bool(route)
    if arm and route:assert any(first)
    if compare:
        assert route==3
        source=bytes(src)
        for (num,xy,amount),buf in ([(p1,bytes(first))] if arm else [])+[(p2,output)]:
            oracle=engine.run(engine.preset(num),source,xy=xy,depth=amount,rate=48000,standalone_init=True)
            assert oracle.pcm==buf,(num,next(x for x,(a,b) in enumerate(zip(oracle.pcm,buf)) if a!=b)//8)
            source=buf
    print('PASS','52→75' if arm else '75 only','frames',blocks*4,'route',route,'USB',mode,'Cue',cues,
          'Master',master,'mute',mute,'BTT',metering,'peak',max(cycles),'compare',compare,'PCM',sha256(output).hexdigest()[:12])
    return buses,cycles
if __name__=='__main__':
    from integrated import build6
    data=build6()[1] if len(sys.argv)==1 else Path(sys.argv[1]).read_bytes()
    print('BIN',sha256(data).hexdigest())
    live(data,compare=True,probe=True)
