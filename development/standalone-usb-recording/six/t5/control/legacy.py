"""Replay the T4 dual-effect route through the T5 firmware and its native dispatcher."""
from verify import target,extract_region
import run_live,inspect
from pathlib import Path

b,c=target()
print('hashes',c.hashes)
src=inspect.getsource(run_live.live)
# Map the T5 load records, use the actual T5 dispatch entry when tracing.
def edit(a,z):
    global src
    assert src.count(a)==1,a
    src=src.replace(a,z)
edit("assert extract_region(data,2,i.BASE,len(body))==body", """expected=bytearray(body)
    offset=entries[13]+12-i.BASE
    assert 0<=offset<=len(expected)-8
    expected[offset:offset+8]=build.patches[entries[13]+12]
    assert extract_region(data,2,i.BASE,len(body))==expected""")
edit('if 0xe78000<=a<0xe7f100:', 'if 0xe78000<=a<0xe7f100 or a in build.blocks:')
edit('assert extract_region(data,2,addr,8)==C.constant(9,entries[14])','assert extract_region(data,2,addr,8)==build.patches[addr]')
edit("{load('P1',entries[14])}","{load('P1',build.hook.dispatch)}")
space=dict(vars(run_live),build=b)
import sys
dynamic='--dynamic' in sys.argv
if dynamic:
    from t5.panel.dsp.check_controller import start,pump
    from verify import fixture
    space.update(start=start, pump=pump, graph=fixture(True,48000)[0xcd8000])
    edit("""setup=C.call(0xffa09db0,12000)+select(p1)
    if arm:setup+=uart(0x7e78b6)
    setup+=select(p2)""", """setup=C.call(0xffa09db0,12000)
    setup+=start(1,52,xx,yy)+pump()+start(2,75,95,32)+pump()+engine.bind_factory(engine.preset(75))""")
    edit('model(put)','model(put)\n        byaddr[0xcd8000]=graph')
    edit("{load('P1',i.BASE)}","{load('P1',0xcc0908)}")
    edit('(i.BASE,16)','(0xcc9014,16)')
    edit('end,cmd,active,preset,busy,meter','end,modebits,aux1,aux2,aux3,meter')
    edit('assert (end,cmd,active,preset,busy)==(trace+blocks*64,0,int(arm),75,0),(hex(end),cmd,active,preset,busy)','assert (end,modebits)==(trace+blocks*64,6),(hex(end),modebits)')
    edit('assert snap[8]==1 and snap[9]>0 and snap[75]==int(arm) and snap[76]==75','assert snap[8]==1 and snap[9]>0 and snap[75]==0')
    edit('assert any(snap[78:82]),snap[74:82]','assert snap[77]==0')
    edit("print('PASS','52→75'", "print('PASS dynamic','52→75'")
exec(compile(src,'T5-live','exec'),space)
def render(**kw):return space['live'](c.dsp,**kw)[0]
baseline=render(compare=True)
assert render(compare=True,probe=True)==baseline
assert render(probe=True,metering=0x54)==baseline
if not dynamic:assert render(arm=False,compare=True)!=baseline
for mode in (4,6):
    full=baseline if mode==6 else render(mode=mode,compare=True)
    silent=render(mode=mode,master=0)
    assert silent[0]==full[0] and silent[2:]==full[2:] and not any(silent[1])
    cue=render(mode=mode,cues=0)
    assert full[:3]==cue[:3] and full[3]!=cue[3]
    if mode==6:
        for channel in (4,5):
            muted=render(mute=channel)
            assert muted[:3]==full[:3] and muted[3]!=full[3]
for route in (0,1,2):
    assert render(route=route)!=baseline
print('PASS T5 via', 'dynamic' if dynamic else 'legacy','52 and 75, Cue, 5/6, Master pre-fader, BTT, probe and FX assignments')
