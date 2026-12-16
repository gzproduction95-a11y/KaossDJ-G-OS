"""Offline DSP routing timing. Runs no device or update commands.

From six/ set KDJ_SIM, KDJ_AS, KDJ_OBJCOPY and KDJ_DEPS and use:
bash t5/control/env.sh ../../t51/delay/measure.py --report ../../t51/delay/measurement.json
"""
import argparse, hashlib, json, random, struct
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from envlab import ASM, OBJCOPY, SIM
import check_dsp_master_runtime as rt
from check_dsp_trace_layout import loaded_ranges
from check_r5_wiring import route_returns
import check_dual_realtime as graph
from extract_dsp_region import extract_region

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
BLOCKS = 320
UART = [(0,0xb6,0x70,127)]
RATE = 48000
DELAY_INJECTED = 28
FIRST_MARK = 517
END_MARK = 960
# A small deterministic, aperiodic test signal. Separate L and R tags.
def markers():
    rnd=random.Random(0x499f)
    return [(rnd.choice([-1,1])*rnd.randint(250,1250),
             rnd.choice([-1,1])*rnd.randint(250,1250))
            if FIRST_MARK<=n<END_MARK else (0,0) for n in range(4*BLOCKS)]
MARK = markers()
ZERO=(0,0)

def input_data(deck, transport,tag=True):
    frames=[]
    test=MARK if tag else [ZERO]*len(MARK)
    for i,x in enumerate(test):
        if transport!='rca' and i<240:
            # The native pre-session delay estimator needs a nonperiodic preamble.
            # Exactly the same ADC training ramp as six/render.py.
            a,b=620000+i*99,-130000-i*88
            frames.append(((a,-a),(b,-b)))
            continue
        v=tuple(i<<8 for i in x) if transport in ("rca","rca_rec") else ZERO
        frames.append((v,ZERO) if deck=="A" else (ZERO,v))
    banks,_=rt.banks(DELAY_INJECTED,BLOCKS,adc_frames=frames,count=BLOCKS,constant_gain=8192)
    route_returns(banks)
    if transport=="rca":
        return banks,None
    from check_dsp_master_block_gate import session_frame
    marker=markers_r6()
    for i in range(161,4*BLOCKS):
        block,k=divmod(i,4)
        pos=block*128+k*16
        for ch in (0,1):
            struct.pack_into("<I",banks,pos+ch*8,(marker[2*((k-1)%4)+ch]<<8)&0xffffffff)
    for i in range(60*4,(BLOCKS-8)*4) if transport!="rca_rec" else ():
        block,k=divmod(i,4)
        pos=block*128+k*16
        # Match render.carrier (A+B selected on 6ch) or run_live.live (4ch).
        row=(*test[i],0,0) if deck=="A" else (0,0,*test[i])
        for ch,v in enumerate(row):
            token=k if ch==0 else (k^2 if ch==1 else 0)
            if transport=="usb4":
                token=k^(3 if ch==1 else 0)
            struct.pack_into("<I",banks,pos+64*(ch//2)+8*(ch%2),((v&65535)<<16)|(token<<8))
    cmds=UART+[(1,*msg) for msg in session_frame(1,8192,65)]
    cmds+=[(b,0xb6,0x75,0x4d) for b in (26,36,52,66,94)]
    return banks,cmds

@lru_cache(None)
def markers_r6():
    from check_r6_hardware_marker import read_trace
    return read_trace()

@lru_cache(None)
def engine():
    return graph.fx.Engine(SIM,ASM,OBJCOPY)

@lru_cache(None)
def assembly(code):
    with TemporaryDirectory() as tmp:
        return rt.assemble(code,ASM,OBJCOPY,Path(tmp))

def prepare_graph(items):
    byaddr={a:bytearray(b) for _,a,b in items}
    assert len(byaddr)==len(items)
    put=graph.prepare_graph(byaddr,RATE)
    for addr in (0xffa0ae46,0xffa07eac,0xffa0806a,0xffa07d70,0xffa0aee4):
        put(addr,rt.halfwords(0x6000,0x0010))
    put(0xff803db0,struct.pack("<I",1))
    put(rt.OBJECT+16,struct.pack("<3I",0xff800720,0xff9000e8,0xff800908))
    byaddr[0x51000]=engine().dma
    starts=sorted(byaddr)
    for a,z in zip(starts,starts[1:]):
        assert a+len(byaddr[a])<=z,(hex(a),hex(z))
    return ELF([(f'.i{a:x}',a,b) for a,b in byaddr.items()])

ELF,INIT,CALL=rt.make_elf,rt.initialize,rt.call
def graph_init(image,*args):
    low,prog,regions=INIT(image,*args)
    # Undo rt's adapter, use original full graph.
    regions[0xffa00000]=bytearray(image[0xffa00000])
    return low,prog,regions

def setup_preset(number,touch=0,x=64,y=64):
    f=engine()
    # Load by factory index, no touch, full depth and release gate.
    return (CALL(0xffa09db0,12000)+CALL(0xadee8c,number-1)+f.bind_factory(f.preset(number))
            +rt.constant(0,516*x)+rt.constant(1,516*y)+rt.constant(2,touch)
            +CALL(0xade58e)+CALL(0xade4aa,127))

@lru_cache(None)
def sections(raw):
    image,ext=rt.source(raw)
    for a,z in loaded_ranges(raw)[1]:
        if 0xcc0000<=a<0xd00000 or 0xe72000<=a<0xe80000:
            ext[a]=extract_region(raw,2,a,z-a)
    return image,ext

def dma_banks(data,phases):
    """Advance all four hardware descriptors. Resolve real TX destinations after return."""
    ptrs=[]
    wrapped=bytearray()
    for block in range(BLOCKS):
        ids=tuple((block+phase)%3 for phase in phases)
        ptr=tuple(0xff800000+off+64*bank for off,bank in zip(rt.OFFSETS,ids))
        descriptors=[desc+16*((bank+2)%3) for desc,bank in zip(rt.DESCS,ids)]
        ptrs.append(ptr)
        wrapped.extend(struct.pack('<6I',*descriptors,*ptr[:2]))
        wrapped.extend(data[block*128:block*128+128])
    return wrapped,ptrs

def dma_assembly(code):
    if 'ready: ' in code:
        write=''.join(rt.load('P0',slot)+'R0=[P3++]; [P0]=R0;\n' for slot in rt.SLOTS)
        key=rt.load('P0',0xff800000+rt.OFFSETS[0])
        target=rt.load('P0',0xff800000+rt.OFFSETS[1])
        assert code.count(key)==code.count(target)==1
        code=code.replace(key,write+'P0=[P3++]; P2=[P3++];').replace(target,'P0=P2;')
        for i in [2,3]:
            slot=rt.load("P0",0xff800000+rt.OFFSETS[i])
            assert code.count(slot)==1
            code=code.replace(slot,rt.load("P0",rt.OBJECT+i*4)+'P0=[P0];')
        code=code.replace('R7+=1;',rt.read_block('P0',rt.OBJECT,16)+'R7+=1;')
    return assembly(code)

def simulate(raw,deck,transport,route,monitor,master=127,phases=(0,1,2,1),tag=True):
    image,extra=sections(raw)
    inputs,cmds=input_data(deck,transport,tag=tag)
    active=cmds is not None
    if phases is not None:
        inputs,pointers=dma_banks(inputs,phases)
    # Use all four real factory controls, then settle the five coefficients.
    assert monitor in ("cue","master","off")
    controls=b''.join(CALL(fn,arg) for fn,arg in (
        (0xe9e008,127), (0xe9e022,127 if monitor=="master" else 0),
        (0xe9e076,127 if deck=="A" and monitor!="off" else 0),
        (0xe9e050,127 if deck=="B" and monitor!="off" else 0)))
    for i in range(5):
        controls+=rt.constant(9,0xff803cf4+i*4)+rt.halfwords(0x9108)
        controls+=rt.constant(9,0xff803c98+i*4)+rt.halfwords(0x9308)
    def setup(address,*args):
        return (controls if address==rt.BATCH else b'')+CALL(address,*args)
    kwargs=dict(call=setup)
    if route.startswith(("idle","hold")):
        preset,*xy=map(int,route[4:].split(','))
        controls+=setup_preset(preset,65535 if route.startswith("hold") else 0,*xy)
        kwargs.update(initialize=graph_init,make_elf=prepare_graph)
    with patch.multiple(rt,BATCH=0x80000,INPUT=0x1000000,UART_INPUT=0x82000,
                        UART_OBJECT=0x83000,PREPARE_HISTORY=0x81000,**kwargs):
        elf=rt.fixture(image,extra,None,assembly if phases is None else dma_assembly,inputs,DELAY_INJECTED,BLOCKS,
                       0 if route=="dry" else 3,False,configured=active,
                       installed=active,gate_commands=cmds,blocks=BLOCKS,master=master)
    opts=[x for x in rt.OPTIONS if not x.startswith('--watch-cycles-break')]
    size=192 if phases is None else 208
    out=rt.run_elf(SIM,[*opts,'--watch-cycles-break=300000000'],elf,BLOCKS*size+(400 if active else 0))
    if phases is not None:
        for i,ptr in enumerate(pointers):
            assert struct.unpack_from("<4I",out,size*i+192)==ptr,(i,ptr,struct.unpack_from("<4I",out,size*i+192))
    rows=list(struct.iter_unpack('<48i'+('16x' if phases is not None else ''),out[:BLOCKS*size]))
    buses={key:[(r[offset+step*k],r[offset+step*k+step//2]) for r in rows for k in range(4)]
           for key,offset,step in [('pre',0,2),('post',8,2),('main',17,4),('phones',33,4),('rec',32,4)]}
    assert buses['main']==buses['post']
    return buses

def compare(main,other):
    """Reference directly to main DAC bus. o[t+offset] matches main[t]."""
    from math import sumprod
    result=[]
    for ch in (0,1):
        ref=[row[ch] for row in main[FIRST_MARK:END_MARK+64]]
        sig=[row[ch] for row in other]
        width=len(ref)
        power=sumprod(ref,ref)
        p=max(map(abs,sig))
        assert p>16384 and power>1e12
        assert not any(sig[:FIRST_MARK])
        def score(offset):
            seq=sig[FIRST_MARK+offset:FIRST_MARK+offset+width]
            norm=(power*sumprod(seq,seq))**.5
            return sumprod(ref,seq)/norm if norm>0 else 0
        first=next(i for i in range(FIRST_MARK,len(sig)) if abs(sig[i])>p//1000)
        lag=max(range(-240,241),key=lambda off:abs(score(off)))
        result.append(dict(peak=p,offset_from_main=lag,first_0p1pct=first,correlation=round(score(lag),9)))
    return result

def trial(raw,deck,transport,route):
    # Remove preamble/activation tail by a second run with only the tag muted.
    def take(tag):
        cues=simulate(raw,deck,transport,route,"cue",tag=tag)
        mast=simulate(raw,deck,transport,route,"master",tag=tag)
        assert all(mast[k]==cues[k] for k in ('main','pre','post','rec'))
        paths={'main':cues['main'],'cue':cues['phones'],'master_hp':mast['phones'],'pre':cues['pre']}
        if transport!='rca':
            for i in range(268,4*(BLOCKS-10)):
                assert tuple(z&~255 for z in cues['pre'][i])==cues['rec'][i],(i,cues['rec'][i])
            paths['rec']=cues['rec']
        return paths
    actual=take(True)
    blank=take(False)
    delta={key:[(a[0]-b[0],a[1]-b[1]) for a,b in zip(actual[key],blank[key])] for key in actual}
    stats={k:compare(delta['main'],v) for k,v in delta.items()}
    summary=' '.join(f"{key}={value[0]['offset_from_main']}({value[0]['correlation']})" for key,value in stats.items())
    print(deck,transport,route,summary)
    return dict(deck=deck,transport=transport,route=route,results=stats,
                pcm_sha256={k:hashlib.sha256(b''.join(struct.pack('<2i',*row) for row in v[400:])).hexdigest() for k,v in actual.items()})

def raw_for(name):
    if name=='1.06':
        raw=rt.DUMP.read_bytes()
        assert hashlib.sha256(raw).hexdigest()==rt.DUMP_SHA
        return raw
    if name in ('T4','T5','T3.3'):
        return next((ROOT/'固件交付'/('DualDeck-'+name)).glob('*.bin')).read_bytes()
    return Path(name).read_bytes()

def run():
    parser=argparse.ArgumentParser()
    parser.add_argument('--versions',nargs='+',default=['1.06','T4','T5'])
    parser.add_argument('--decks',nargs='+',default=['A','B'])
    parser.add_argument('--transports',nargs='+',default=['rca','usb4','usb6'])
    parser.add_argument('--routes',nargs='+',default=['dry','idle52'])
    parser.add_argument('--report',type=Path)
    args=parser.parse_args()
    report={'rate':RATE,'units':'stereo frames','injected_a_delay':DELAY_INJECTED,'version':{}}
    for ver in args.versions:
        raw=raw_for(ver)
        digest=hashlib.sha256(raw).hexdigest()
        print(ver,digest)
        rows=[]
        for t in args.transports:
            if ver=='1.06' and t!='rca':continue
            for deck in args.decks:
                for route in args.routes:
                    rows.append(trial(raw,deck,t,route))
        report['version'][ver]={'dsp_sha256':digest,'cases':rows}
    if args.report:
        args.report.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n')

if __name__=='__main__':run()
