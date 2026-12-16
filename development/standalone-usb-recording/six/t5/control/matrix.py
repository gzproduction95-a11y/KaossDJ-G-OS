"""Cross-check both actual dispatch orders in BF527, using the same factory input.
Only snapshots of loaded (not yet playing) graphs are reused across orderings.
The MDMA model journals all RAM writes so no previous pair's history survives.
"""
from verify import *
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
from envlab import SIM

SNAP=0x2000000
OUTPUT=0x3000000
JOURNAL=0x4000000
WIRES=((0x3c0,0x27e8-0x3c0),(0x4080,0x13ac-0x80))
LENGTH=sum(n for a,n in WIRES)
STEP=2*LENGTH
def reg(alt,off):
    if alt:return DATA+off
    if off>=0x4000:return d.WORK+off-0x4000
    return d.DATA+off
def copy_context(alt,save):
    q=['.text']
    for i,(off,n) in enumerate(WIRES):
        source,dest=('P1','P0') if save else ('P0','P1')
        q+=[load('P1',reg(alt,off)),load('P2',n//4),
            f'LSETUP(rd{i},wr{i}) LC0=P2;',f'rd{i}: R0=[{source}++];',f'wr{i}: [{dest}++]=R0;']
    return asm('\n'.join(q)+'\n')
def collect(ids):
    g=fixture(True,48000).copy()
    g[0x58000]=player(False)
    g[0x100000]=make_input(512)
    # New instance on every load; no history writes until first audio tick.
    c=b''
    cp=copy_context(0,True)+copy_context(1,True)
    for i,n in enumerate(ids):
        c+=init()+d.preset(engine,n,(106,116),127)+load_shadow(n)
        for base in [0x58000,0x50000]:
            c+=C.constant(0,0x100000)+C.constant(1,256)+C.constant(2,0x4000000)+C.call(base)
        c+=C.constant(8,SNAP+STEP*i)+cp
    size=STEP*len(ids)
    c+=asm(f""".text
{load("P1",SNAP)} {load("P0",size)}
LSETUP(rd,wr) LC0=P0;
rd: R0=B[P1++] (Z);
wr: OUTC R0;
""")+C.halfwords(0x6000,C.HALT)
    assert len(c)<60000
    out=run(g,c,1800000000)
    assert len(out)==size
    return out
@lru_cache(None)
def journal_dma():
    src=(fx.LAB.parent/'dub_echo_mdma.S').read_text()
    src=src.replace(' W[P3] = R0.L;', f''' W[P3] = R0.L;
 {load('P5',JOURNAL)}
 R1=P3; P5=[P5]; [P5++]=R1;
 R1=P5; {load('P5',JOURNAL)} [P5]=R1;''')
    return asm(src)
@lru_cache(None)
def run_graph(frames):
    return asm(f""".text
/* P3 and P4 own the two snapshots. P5 owns the output cursor. */
{load('P0',JOURNAL)} P1=P0; P1+=4; [P0]=P1;
{load('P0',isr.MODE)} [P0]=R7;
R6={frames} (X);
{load('R5',0x100000)}
tick: P1=R5; R0=[P1++]; R1=[P1++]; R5=P1;
{load('P0',d.DATA+0x908)} [P0]=R0; [P0+4]=R1;
{load('R0',d.DATA+0x720)} {load('R1',d.WORK+0xe8)}
{load('P1',isr.BASE)} CALL(P1);
{load('P0',d.DATA+0x918)} R0=[P0]; R1=[P0+4]; [P5++]=R0; [P5++]=R1;
R6+=-1; CC=R6==0; IF !CC JUMP tick;
{load('P1',JOURNAL)} P0=[P1]; P1+=4; R0=0;
undo: CC=P1==P0; IF CC JUMP finish;
P2=[P1++]; W[P2]=R0.L; JUMP undo;
finish: RTS;
""".replace('/* P3','/* P3').replace('.text\n',''' .text
[--SP]=RETS;
SP+=-12;
''').replace('finish: RTS;', 'finish: SP+=12; RETS=[SP++]; RTS;'))
def batch(data,rows,count,frames):
    g=fixture(True,48000).copy()
    g[SNAP]=data;g[0x100000]=make_input(1024)[256*8:512*8]
    g[0x58000]=run_graph(frames)
    g[0x5a000]=copy_context(0,False)+C.halfwords(0x0010)
    g[0x5b000]=copy_context(1,False)+C.halfwords(0x0010)
    ctl=init()+load_shadow(1)
    # The original and detached voices exchange jobs, without changing
    # program order. Emitted L/R audio must agree for every sample.
    ctl+=asm(f""".text
{load('P3',SNAP+rows.start*STEP)}
{load('P5',OUTPUT)}
{load('R4',len(rows))}
row:
{load('P4',SNAP)}
pair:
CC=P3==P4; IF CC JUMP skip_same;
P0=P3; {load('P1',0x5a000)} CALL(P1);
{load('P0',LENGTH)} P0=P0+P4; {load('P1',0x5b000)} CALL(P1);
R7=2; {load('P1',0x58000)} CALL(P1);
P0=P4; {load('P1',0x5a000)} CALL(P1);
{load('P0',LENGTH)} P0=P0+P3; {load('P1',0x5b000)} CALL(P1);
R7=6; {load('P1',0x58000)} CALL(P1);
skip_same:
{load('P0',STEP)}
P4=P4+P0; {load('P1',SNAP+STEP*count)}
CC=P4==P1; IF !CC JUMP pair;
P3=P3+P0; R4+=-1; CC=R4==0; IF !CC JUMP row;
{load('P1',OUTPUT)}
{load('P0',len(rows)*(count-1)*frames*16)}
LSETUP(rd,wr) LC0=P0;
rd: R0=B[P1++] (Z);
wr: OUTC R0;
""")+C.halfwords(0x6000,C.HALT)
    elf=C.make_elf([('.entry',C.ENTRY,ctl),('.mdma',0x51000,journal_dma())]+[(f'.a{a:x}',a,b) for a,b in g.items()])
    with TemporaryDirectory() as tmp:
        f=Path(tmp)/'matrix.elf';f.write_bytes(elf)
        args=[SIM,*C.SIM_OPTIONS[:-1],'--watch-cycles-break=1900000000','--memory-region=0xffc00000,0x10000',str(f)]
        p=subprocess.run(args,capture_output=True,timeout=300)
    assert not p.returncode,(p.returncode,p.stderr[-300:])
    assert len(p.stdout)==len(rows)*(count-1)*frames*16
    results=[]
    for i,(idx,jdx) in enumerate((x,y) for x in rows for y in range(count) if x!=y):
        a,b=(p.stdout[(2*i+k)*frames*8:(2*i+k+1)*frames*8] for k in (0,1))
        results.append((idx,jdx,a==b,any(a),sha256(a).hexdigest()[:12]))
    return results
if __name__=='__main__':
    import argparse
    ap=argparse.ArgumentParser()
    ap.add_argument('--samples',type=int,default=16)
    ap.add_argument('ids',nargs='*',type=int)
    o=ap.parse_args()
    ids=o.ids or list(range(1,87))
    print('hashes',target()[1].hashes)
    fixture(True,48000)
    with ThreadPoolExecutor(3) as p:
        data=b''.join(p.map(collect,[ids[k:k+15] for k in range(0,len(ids),15)]))
        print('snapshots',len(ids),sha256(data).hexdigest(),flush=True)
        todo=[range(k,min(k+5,len(ids))) for k in range(0,len(ids),5)]
        for result in p.map(lambda rows:batch(data,rows,len(ids),o.samples),todo):
            for i,j,match,sig,h in result:print(ids[i],ids[j],'match' if match else 'FAIL',int(sig),h)
