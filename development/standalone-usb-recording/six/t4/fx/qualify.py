"""One-command T4 qualification. Run bash fx/env.sh qualify.py from six/t4."""
from hashlib import sha256
from integrated import build6
from verify_fx import trial
from run_live import live

def main():
    if not __debug__: raise RuntimeError("Do not disable assertions")
    v,data,*_=build6()
    print("QUALIFY VSB",sha256(v).hexdigest(),"DSP",sha256(data).hexdigest())
    print("OFFLINE GNU simulator, synchronous MDMA and explicit event pumping; no device")
    print("C6 33 -> touch 52 -> B6 78 7E C6 4A B6 6E 64 -> touch 75.")
    print("The ISR fixture captures each of the four input and intermediate stereo samples.")
    print("Where requested B6 78 7F twice back-to-back must produce one capture.")
    print("Injected scheduling, no live DMA or ISR contention. Peak excludes preset loader.")
    peaks=[]
    def render(**kwargs):
        buses,work=live(data,**kwargs)
        peaks.append(max(work))
        return buses
    baseline=render(compare=True)
    assert render(compare=True,probe=True)==baseline
    for n in (35268,35214,47268,47214):
        assert render(probe=True,metering=0x54,warm=n)==baseline
    assert render(probe=True,compare=True,depth=58)!=baseline
    assert render(arm=False,compare=True)!=baseline
    for fmt in (4,6):
        full=baseline if fmt==6 else render(mode=fmt,compare=True)
        silent=render(mode=fmt,master=0)
        assert silent[0]==full[0] and silent[2:]==full[2:] and not any(silent[1])
        cue=render(mode=fmt,cues=0)
        assert full[:3]==cue[:3] and full[3]!=cue[3]
        if fmt==6:
            for channel in (4,5):
                muted=render(mute=channel)
                assert muted[:3]==full[:3] and muted[3]!=full[3]
    for route in (0,1,2):
        assert render(route=route)!=baseline
    print('PASS isolated Cue, 5/6, Master pre-fader and active FX assignments')
    print('PASS live callback peak',max(peaks),'/ 43008; cases',len(peaks))
    print('Voice tests now call native loader and native pad directly, with frozen and live state')
    cases=[
        dict(warm=256,after=(52,(106,116),127)),
        dict(hold=True,touch=False,warm=256,after=(52,(106,116),127),event=(180,90,32,65535)),
        dict(touch=False),
        dict(warm=256,arm=0),
        dict(first=(75,(0,0),63)),
        dict(first=(52,(0,0),32),second=(75,(95,32),100),event=(128,42,18,65535)),
        dict(first=(52,(127,127),48),second=(75,(0,127),64),event=(240,0,127,0)),
        dict(frames=4096,warm=4000,event=(1024,95,32,0))
    ]
    for case in cases: trial(binfile=data,**case)
    print('PASS native loader, direct controls, nonzero history, Hold, release, XY change, depths, return to single, cases',len(cases))
    print('PASS T4 52 → 75 software qualification. Actual timing, DMA and physical audio not tested.')
if __name__=='__main__':main()
