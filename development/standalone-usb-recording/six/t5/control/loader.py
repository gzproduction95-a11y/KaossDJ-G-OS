"""T5 Blackfin secondary preset loader. Build exclusively from the frozen T4 SPI image."""
from shadow import *
import rolling
from side import replace
from t5.storage.spi import T4_BIN
from t5.engine import isr,fast_graph
from t5.panel.dsp import controller
import integrate
from dataclasses import dataclass

ENTRY=0xccb000
FIXUPS=0xcf5000
READY=0xcc9020
REMAP=ENTRY+0x30
BANK=768000
def pad(b):
    return bytes(b).ljust((len(b)+3)&~3,b'\0')

def slot_table():
    records=b''
    for n in range(1,121):
        slots,count=indices(n)
        modules=[engine.preset(n)[fx.FIRST+j*fx.STRIDE] for j in range(5)]
        active=[i for i,k in enumerate(modules) if any(engine.descriptor(k)[5:7])]
        native=[(i%4)+q for i in active for q in range(2 if modules[i]==37 else 1)]
        mirror=[slots[i]+q for i in active for q in range(2 if modules[i]==37 else 1)]
        assert len(set(native))==len(native)==count and all(x<4 for x in native)
        assert sorted(mirror)==list(range(count))
        records+=bytes(slots+[count,0,0])
    return records

def relocation(base):
    # Sparse halfword overrides. Never write the original code or its data.
    # 255 advances an extra 254 halfwords; zero terminates each run.
    data=bytearray()
    for a,b in [*SEGMENTS,*((x,x+z) for x,y,z in RODATA)]:
        stage=code()[new(a)];old=extract_region(base,2,a,b-a)
        data+=pack('<III',a,new(a),len(stage)//2)
        index=0
        for i in range(0,len(stage),2):
            if stage[i:i+2]==old[i:i+2]:continue
            delta=i//2-index
            while delta>254:
                data.append(255);delta-=254
            assert 1<=delta+1<255 or delta==254
            if delta==254:data.append(255);delta=0
            data.append(delta+1)
            data+=stage[i:i+2]
            index=i//2
        data.append(0)
        data=bytearray(pad(data))
    data+=bytes(4)
    assert FIXUPS+len(data)<0xcfeda4
    return bytes(data)

def init_source(prune,table):
    def invoke(target):return load('P1',target)+' CALL (P1);\n'
    def clear(label,addr,length):
        assert length%4==0
        return f"""
{load('P0',addr)}
{load('P1',length//4)}
R0=0;
LSETUP(z{label},z{label}) LC0=P1;
z{label}: [P0++]=R0;
"""
    def put(addr,v):return load('P0',addr)+load('R0',v)+' [P0]=R0;\n'
    g=image()
    seed=''
    for a,off,length in [(WORK,0,0xe8),(GLOBAL,0,0xb0),(DATA,0x3198,0x1c)]:
        for i in range(off,off+length,4):
            v,=unpack_from('<I',g[a],i)
            if v:seed+=put(a+i,v)
    # The two delayed reads in preset 79 have independent per-channel bases.
    # Both store their relative right-channel displacement in halfwords.
    correction_addr=WORK+0x368+2*520+0x14
    right=((SLOTS[3]-SLOTS[2])//2)&0xffffffff
    return f"""
.text
JUMP.L graph_load;
.org 0x10
JUMP.L graph_xy;
.org 0x20
JUMP.L graph_stop;
.org 0x30
/* The native fifth delay group never overlaps a used first group in the
   120 factory recipes. Route index 4 back to zero to release its bank. */
JUMP remap;
.org 0x40
JUMP.L prime_primary;
remap:
BITCLR(R0,2);
{load('R1',BANK)}
{load('R2',d.HISTORY)}
R0*=R1; R0=R0+R2;
RTS;

graph_load:
LINK 0;
[--SP]=(R7:4,P5:3);
SP+=-12;
R7=R0; R6=R1; R5=R2;
R0=86 (X); CC=R7<R0 (IU); IF !CC JUMP load_done;
{load('P1',READY)}
R0=[P1]; CC=R0==1; IF CC JUMP staged;
{load('P5',FIXUPS)}
next_chunk:
P0=[P5++]; CC=P0==0; IF CC JUMP complete;
P1=[P5++]; P2=[P5++]; P4=P1;
LSETUP(copy,store) LC0=P2;
copy: R1=W[P0++] (Z);
store: W[P1++]=R1;
R3=255 (X);
next_word:
R0=B[P5++] (Z);
CC=R0==0; IF CC JUMP next_run;
R0+=-1; P2=R0;
P4=P4+(P2<<1);
R0+=1; CC=R0==R3; IF CC JUMP next_word;
R1=B[P5++] (Z); R2=B[P5++] (Z); R2<<=8; R1=R1|R2;
W[P4]=R1.L;
JUMP next_word;
next_run:
R0=P5; R0+=3; BITCLR(R0,0); BITCLR(R0,1); P5=R0;
JUMP next_chunk;
complete:
SSYNC; CSYNC;
{put(READY,1)}
staged:
/* Nothing read by an active primary graph is zeroed by this loop. */
{clear('ctx',DATA,0x8800)}
{seed}
{load('P1',0xe93888)} R1=[P1]; {load('P0',GLOBAL+0x88)} [P0]=R1;
{load('P1',0xe93894)}
R1=[P1]; {load('P0',GLOBAL+0x94)} [P0]=R1;
{load('P0',table)}
R0=R7; R0<<=3; P1=R0; P4=P0+P1;
{load('P0',TABLE)}
{load('P3',table-16)}
P2=5;
LSETUP(map,save_map) LC0=P2;
map: R0=B[P4++] (Z); P1=R0; P1=P3+(P1<<2); R0=[P1];
save_map: [P0++]=R0;
R4=B[P4] (Z);
CC=R4==0; IF CC JUMP init;
P4=P3;
clear_bank:
P0=[P4++];
{load('P1',BANK//4)}
R0=0;
LSETUP(zbank,zbank) LC0=P1;
zbank: [P0++]=R0;
R4+=-1; CC=R4==0; IF !CC JUMP clear_bank;
init:
{invoke(new(0xad517c))}
{invoke(new(0xadebda))}
R0=R7;
{invoke(new(0xadee8c))}
R0=R7; CALL prime_shadow;
R0=R6; R1=R5; CALL graph_xy;
R0=127 (X); {invoke(new(0xade4aa))}
R0=78 (X); CC=R7==R0; IF !CC JUMP clean;
{put(correction_addr,right)}
clean:
{invoke(prune)}
SSYNC;
load_done:
SP+=12;
(R7:4,P5:3)=[SP++];
UNLINK; RTS;

graph_stop:
{load('P1',READY+4)} R0=[P1]; R1=[P1+4]; R2=0;
JUMP go_xy;
graph_xy:
{load('P1',READY+4)} [P1]=R0; [P1+4]=R1;
R2=65535 (Z);
go_xy:
R3=516 (X); R0*=R3; R1*=R3;
{load('P1',new(0xade58e))}
JUMP (P1);
{rolling.primer()}
"""

@dataclass
class Build:
    blocks:dict
    patches:dict
    hook:object
    work:bytes
    legacy:dict
def build():
    base=bytearray(T4_BIN); old=integrate.layout(raw)[1]
    spec=fast_graph.production(raw,asm)
    dispatch=rolling.dispatch(old[14],**spec["dispatch_parameters"])
    isr.patch_routes(base,dispatch.dispatch,factory=raw,previous=old[14])
    blocks=controller.patch(base)
    blocks.update(spec["blocks"])
    replace(base,0xad50c8,extract_region(raw,2,0xad50c8,4),direct_jump(0xad50c8,REMAP))
    # T4's special frozen 52/75 path still clears its original two banks.
    # The regular loader must not clear a bank active in the second graph.
    replace(base,old[13]+12,asm('.text\n'+load('R2',5*BANK)+'\n'),
            asm('.text\n'+load('R2',4*BANK)+'\n'))
    patches={}
    for a,size in [(controller.UART,4),(controller.WORKER,12),(controller.PRIMARY_LOAD,4),
                   (0xad50c8,4),(old[13]+12,8),*((addr,8) for addr in isr.ROUTES)]:
        patches[a]=extract_region(base,2,a,size)
    records=relocation(base)
    regions=code()
    table=ENTRY+0x800
    payload=asm(init_source(dispatch.prune_shadow,table))
    assert len(payload)<=0x7f0,len(payload)
    payload=payload.ljust(0x7f0,b'\0')+pack('<4I',*SLOTS)+slot_table()
    blocks.update({0xcc9000:0x50,0xcc9050:pad(image()[0xcc9050]),
                   isr.BASE:pad(dispatch.payload),ENTRY:pad(payload),
                   FIXUPS:records,0xccc000:regions[0xccc000],0xccc100:regions[0xccc100]})
    spans=sorted([(a,a+(b if isinstance(b,int) else len(b))) for a,b in blocks.items()]+
        [(k,k+len(v)) for k,v in code().items() if k not in blocks]+
        [(DATA,DATA+0x8800),(TAIL,TAIL+384000)]+[(a,a+BANK) for a in SLOTS])
    for (_,end),(start,_) in zip(spans,spans[1:]):assert end<=start,(hex(end),hex(start))
    return Build(blocks,patches,dispatch,base,old)
if __name__=='__main__':
    b=build()
    print('LOAD',sum(len(p) for p in b.blocks.values() if not isinstance(p,int)), 'fixups',len(b.blocks[FIXUPS]))
