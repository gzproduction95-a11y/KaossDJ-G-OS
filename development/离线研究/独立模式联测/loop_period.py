"""Look for repeat periods in PCM without assuming that a trigger means a clean loop."""
from render_edges import trial,fx,SIM,ASM,OBJCOPY
from struct import iter_unpack
from math import sqrt
def check():
    e=fx.Engine(SIM,ASM,OBJCOPY)
    for p in (67,77,66):
        r=trial(e,p,24576,size=102400,xy=(66,95))
        x=[a/2**31 for a,b in iter_unpack('<ii',r.pcm)]
        # Independent white-noise source. Search common musical intervals and the
        # closest +/- 2 samples, report only, don't require a specific division.
        def corr(t,n,s):
            a=x[t:t+n]
            b=x[t-s:t-s+n]
            ma,mb=sum(a)/n,sum(b)/n
            a=[v-ma for v in a]
            b=[v-mb for v in b]
            denom=sqrt(sum(v*v for v in a)*sum(v*v for v in b))
            return sum(l*r for l,r in zip(a,b))/denom if denom>1e-14 else None
        for t in (56000,98000):
            scores=[]
            for v in (375,750,1500,3000,6000,12000,24000,48000):
                if v+2>t-24576:continue
                candidates=[(corr(t,4096,v+j),j) for j in (0,-1,1,-2,2)]
                valid=[c for c in candidates if c[0] is not None]
                if valid:
                    high,j=max(valid,key=lambda c:c[0])
                    scores.append(f"{v}{j:+d}={high:.5f}")
            print(p,t,"p-p",max(x[t:t+4096])-min(x[t:t+4096])," ".join(scores) or "flat",flush=True)
if __name__=='__main__':check()
