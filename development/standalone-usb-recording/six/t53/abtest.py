"""No device. Same PCM and time with second FX off, T5.2 and scaled. 
Identical samples outside the interval using the secondary effect required."""
from level import *
from contextlib import nullcontext
from contextlib import redirect_stdout
import sys,io,json,hashlib
root=Path(__file__).resolve().parent
def sha(b):return hashlib.sha256(b).hexdigest()
def short(c,n,xy,p,y=127):
    with redirect_stdout(io.StringIO()) as log:
        seq=run52(c,n,xy,p,frames=2048,depth=y)
    r=log.getvalue().splitlines()
    assert len(r)==4
    return {'n':n,'xy':xy,'pitch':p,'depth':y,'db':[stats(v) for v in seq],'hash':[sha(v) for v in seq],'meta':r}
def go(c,bits):
    out=[]
    for xy,p,y in [((64,64),64,127),((106,116),64,127),((0,0),0,127),((127,127),127,127),((64,64),64,64)]:
        dry=short(c,0,xy,p,y)
        tests=[42,34,75] if xy==(64,64) and y==127 else [42]
        for n in tests:
            wet=short(c,n,xy,p,y)
            assert dry['hash'][0]==wet['hash'][0] and dry['hash'][1]!=wet['hash'][1]
            assert dry['hash'][2:]==wet['hash'][2:]
            delta=[round(a-b,2) for a,b in zip(wet['db'][1],dry['db'][1])]
            out.append(dict(dry=dry,wet=wet,delta=delta))
            print('PASS outside interval, n,xy,pitch,depth,delta pk/rms',n,xy,p,y,delta[:2],flush=True)
    (root/f'level{bits}.json').write_text(json.dumps(dict(hashes=c.hashes,results=out),indent=2))
if __name__=='__main__':
    bits=int(sys.argv[1])
    if bits:
        with variant(bits) as c:go(c,bits)
    else:
        with isolated():
            _,c=candidate()
            assert c.dsp==next(D.glob('*.bin')).read_bytes() and c.vsb==next(D.glob('*.vsb')).read_bytes()
            go(c,0)
