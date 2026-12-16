"""Only simulate commercial 1.06 DMA formatting after desktop packing."""
import envlab
from packing import STOCK,VSB_SHA,sha256,dma_fixture,DMA_BANKS,OUTPUT,STATE,decode,call,ISR,read,recover
from source_vectors import frames,pack6
from struct import pack
import json
def vectors():
    raw=STOCK.read_bytes()
    assert sha256(raw).hexdigest()==VSB_SHA
    cpu,done,_=dma_fixture(raw[256:],None)
    for mute in range(-1,6):
        x=frames(mute)
        result=[]
        for pos in range(0,len(x),4):
            chan,_,_,t0,t2=DMA_BANKS[(pos//4)%2]
            done.clear()
            done.add(chan)
            cpu.mem_write(OUTPUT,pack('<16I',*(v<<8 for f in x[pos:pos+4] for v in pack6(f))))
            call(cpu,ISR)
            a,b=[decode(read(cpu,STATE+off,32)) for off in (t0,t2)]
            for n in range(0,8,2):
                words=[i>>4 for i in a[n:n+2]+b[n:n+2]]
                assert recover(words)==x[pos+n//2]
                result.append(words)
        yield result
if __name__=='__main__':
    blocks=list(vectors())
    print(json.dumps(blocks,separators=(',',':')))
