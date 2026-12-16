"""Read-only compatibility tests. T3.3 bin to temporary GNU simulator fixtures."""
from trial import *
def compare():
 for pair in [(52,52),(52,75),(75,52),(75,75)]:
  params=dict(blocks=1024,lift=True)
  off=run(pair,check=True,**params)
  on=run(pair,btt=34455,**params)
  assert on[0]==off[0] and on[2]==8998 and off[2]==0
  print('PASS',pair,'identical DSP output blocks',len(on[0]),'max increase',max(v-u for u,v in zip(off[1],on[1])),flush=True)
def audio():
 for mode in (4,6):
  pair=(52,75)
  def test(**kw):return r.buses(run(pair,mode=mode,blocks=152,btt=1000,**kw)[0])
  loud=test()
  silent=test(master=0)
  assert loud[0]==silent[0] and loud[2:]==silent[2:] and not any(silent[1])
  no_cue=test(cues=0)
  assert no_cue[:3]==loud[:3] and no_cue[3]!=loud[3]
  if mode==6:
   for i in [4,5]:
    changed=test(mute=i)
    assert changed[:3]==loud[:3] and changed[3]!=loud[3]
  print('PASS',mode,'Master zero preserves return, Cue only changes headphone, 5/6 isolated if present',flush=True)
if __name__=='__main__':
 if not __debug__: raise SystemExit('assertions required')
 baseline()
 if sys.argv[1]=='compare':compare()
 if sys.argv[1]=='audio':audio()
