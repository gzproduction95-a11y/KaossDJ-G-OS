"""Isolated control-to-PCM latency for factory presets. No hardware or release file output."""
import sys,random
from unittest.mock import patch
from envlab import ROOT,SIM,ASM,OBJCOPY
sys.path.insert(0,str(ROOT/'效果器分析/效果引擎'))
import fx_lab as fx
from controls import Desk
def trial(engine,n,at,size=1408,xy=(66,95)):
    rng=random.Random(2301)
    pcm=fx.packed_frames((rng.randrange(-2**26,2**26),rng.randrange(-2**26,2**26)) for _ in range(size))
    preset=engine.preset(n)
    modules={preset[fx.FIRST+fx.STRIDE*i] for i in range(5)}
    assert all(1<=m<=44 for m in modules)
    old=fx.dsp.call
    def start(a,r0=None):
        if a==0xadee8c:return old(a,n-1)
        if a==0xade58e:return fx.dsp.constant(2,0)+old(a,r0)
        return old(a,r0)
    # Retain native size and descriptor bounds. Exercise only the named factory records.
    with patch.object(fx,'SUPPORTED_STOCK',modules),patch.object(fx.dsp,'call',start),patch.object(fx,'PRESET_RECORD',fx.struct.unpack('<I',engine.region(fx.INDEX+4*(n-1),4))[0]):
        return engine.run(preset,pcm,xy=xy,change=(at,*xy) if at is not None else None)
def first(a,b):
    return next((i//8 for i,(x,y) in enumerate(zip(a.pcm,b.pcm)) if x!=y),None)
def check(numbers=range(66,87)):
    engine=fx.Engine(SIM,ASM,OBJCOPY)
    for n in numbers:
        desk=Desk();desk.select(n);desk.midi(0,250)
        for tick in range(48):desk.midi(1000*tick,248)
        desk.touch(47840,66,95);assert not desk.events
        desk.midi(48000,248)
        aligned=desk.events[0][0]-47488
        assert aligned==512
        before=trial(engine,n,None)
        late=trial(engine,n,aligned)
        early=trial(engine,n,aligned-160)
        a,b=first(early,before),first(late,before)
        assert (a,b)==(352,512) and any(before.pcm) and any(late.pcm),(n,a,b)
        print(n,a,b,late.peak_cycles,sep=',',flush=True)
if __name__=='__main__':check()
