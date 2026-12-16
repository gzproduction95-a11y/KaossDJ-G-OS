"""A second exhaustive dispatcher check with synthetic nonzero delay memory.
This exercises delayed read paths, NOT a physical continuous warm-up.
"""
import inspect
import matrix as m
from verify import d,SLOTS,BANK,TAIL,asm,load,pack

def prime():
    fill=''
    for i,(base,size) in enumerate([(d.HISTORY,4*BANK),*((a,BANK) for a in SLOTS),(0x5adb1c,384000),(TAIL,384000)]):
        fill+=f"""
{load('P0',base)}
{load('P1',size//4)}
{load('R0',0x12341234)}
LSETUP(z{i},z{i}) LC0=P1;
z{i}: [P0++]=R0;
"""
    return asm('.text\n'+fill)
m.prime=prime
for func,a,b in ((m.run_graph,'P1+=4; R0=0;', 'P1+=4; R0=4660 (X);'),
                 (m.batch,'ctl=init()+load_shadow(1)','ctl=init()+load_shadow(1)+prime()')):
    src=inspect.getsource(func)
    assert src.count(a)==1
    exec(compile(src.replace(a,b),'history_matrix','exec'),vars(m))
if __name__=='__main__':
    ids=list(range(1,87))
    print('hashes',m.target()[1].hashes)
    print('Synthetic homogeneous 0x1234 history, 256-frame parameter warmup, 16 output frames')
    m.fixture(True,48000)
    with m.ThreadPoolExecutor(3) as p:
        data=b''.join(p.map(m.collect,[ids[k:k+15] for k in range(0,len(ids),15)]))
        print('snapshots',len(ids),m.sha256(data).hexdigest())
        todo=[range(k,min(k+5,len(ids))) for k in range(0,len(ids),5)]
        for result in p.map(lambda rows:m.batch(data,rows,len(ids),16),todo):
            for i,j,match,sig,h in result:print(ids[i],ids[j],'match' if match else 'FAIL',int(sig),h)
