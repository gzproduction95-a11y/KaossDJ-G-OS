"""Relative DSP cost across ordered distinct pairs. No hardware timing assertions.
Start and stop CYCLES for each dispatch. Count the simulator's synchronous
MDMA in a nested timer, then subtract its cost. The wrapper's fixed overhead
remains in the score, so only the independent long-run bench gives estimates.
"""
import inspect,struct,sys
from pathlib import Path
import matrix as m
from verify import *
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'engine'))
import dma_timing as timing

def measure(g):
    kernel=0xcd8000
    g[kernel]=bytearray(g[kernel])
    for site,target,width,handler in ((0xFFA0340E,timing.ENTRY_WRITE,20,0x51000),(0xFFA034AE,timing.ENTRY_READ,32,0x51040)):
        off=site-isr.MIX
        g[kernel][off:off+width]=fx.branch_to_fixture(kernel+off,target,width)
        g[target]=asm(timing.handler(handler))
m.measure=measure
m.struct=struct
def edit(source,a,b):
    assert source.count(a)==1,a
    return source.replace(a,b)
src=inspect.getsource(m.run_graph)
src=edit(src,"R6={frames} (X);","R0=SYSCFG; BITSET(R0,1); SYSCFG=R0; R6={frames} (X);")
src=edit(src,"{load('R0',d.DATA+0x720)}","""{load('P1',0x5f100)} R1=0; [P1]=R1; [P1+4]=R1;
{load('R0',d.DATA+0x720)}""")
src=edit(src,"{load('P1',isr.BASE)} CALL(P1);","""{load('P1',isr.BASE)} R2=CYCLES; [SP]=R2; CALL(P1);
R2=CYCLES; R1=[SP]; R2=R2-R1; {load('P0',0x5f100)}
R1=[P0]; R2=R2-R1; [P5++]=R2; R1=[P0+4]; [P5++]=R1;""")
src=edit(src,"R0=[P0]; R1=[P0+4]; [P5++]=R0; [P5++]=R1;","R0=[P0]; R1=[P0+4];")
exec(compile(src,'measure_dispatch','exec'),vars(m))
src=inspect.getsource(m.batch)
src=edit(src,'g[SNAP]=data;', 'measure(g);g[SNAP]=data;')
src=edit(src,'results.append((idx,jdx,a==b,any(a),sha256(a).hexdigest()[:12]))','''def cost(buf):
            v=list(struct.iter_unpack('<II',buf))
            assert all(0<ticks<50000 and 0<n<=4 and n%2==0 for ticks,n in v),v
            return max(sum(t for t,n in v[k:k+4]) for k in range(0,len(v),4))
        results.append((idx+1,jdx+1,cost(a),cost(b)))''')
exec(compile(src,'rank_pairs','exec'),vars(m))
if __name__=='__main__':
    print('hashes',target()[1].hashes)
    ids=list(range(1,87))
    fixture(True,48000)
    with ThreadPoolExecutor(2) as pool:
        data=b''.join(pool.map(m.collect,[ids[k:k+15] for k in range(0,len(ids),15)]))
        print('snapshots',len(ids),sha256(data).hexdigest())
        results=[]
        for rows in pool.map(lambda rows:m.batch(data,rows,86,16),[range(k,min(k+5,86)) for k in range(0,86,5)]):
            results.extend(rows)
            print('checked',len(results))
        assert len(set((a,b) for a,b,x,y in results if a!=b))==7310
        print('PASS distinct pair screening. Relative cost only, not device cycles.')
        for row in sorted(results,key=lambda row:max(row[2:]),reverse=True):print(*row)
