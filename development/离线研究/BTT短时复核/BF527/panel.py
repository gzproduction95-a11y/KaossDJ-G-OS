"""Run actual T3.3 button handlers and BF527 DSP. Python carries hint/result.
Not a test of a physical serial link or an installed firmware pair."""
import sys,os,struct
from pathlib import Path
D=Path(__file__).resolve().parent
sys.path.insert(0,str(D.parents[2]/'standalone-usb-recording/six/t33'))
from test_snap import Desk,TAP,m,init,ADDR,expected
import stream
from verify import pcm,run
def check():
 init()
 code=stream.harness()
 for i,tapping,key,locked in [(184,0,m.A,False),(184,68,m.A,False),(184,72,m.B,False),(64,0,m.B,True),(311,0,m.A,False)]:
  desk=Desk();desk.c.hook_del(desk.stack)
  if locked:desk.sync()
  start=4040 if locked else 5000
  if tapping:
   for j in range(4):
    t=start+round(240000*j/tapping)
    desk.time(t);desk.keys(TAP);desk.time(t+80);desk.keys(0)
   start=t+500
  before=desk.bpm()
  hint=before if tapping else 0
  if tapping:assert abs(hint-tapping*100)<10,(hint,tapping)
  desk.time(start);desk.keys(TAP);desk.keys(TAP|key);desk.service(start+40)
  assert m.read(desk.c,ADDR,1)==bytes([1 if key==m.A else 2])
  with pcm.open('rb') as f:
   f.seek(i*96000)
   out=run(code,[(0x40000,stream.init(0x40000,hint)),(0x50000,f.read(96000))],8)
  a,b=struct.unpack('<II',out)
  # Explicit simulated transport. The panel's commit/encoder code is native.
  desk.c.mem_write(ADDR+32,struct.pack('<I',a))
  if locked:
   for j in range(48,193):desk.pulse(j)
  assert desk.bpm()==before
  desk.keys(key);desk.service(start+12100);desk.keys(0);desk.service(start+12200)
  result=desk.bpm()
  assert result==(before if locked or not a else expected(a)),(result,a,before)
  if i==184:
   if tapping:assert result==7000
   else:
    assert result==14000
    desk.keys(TAP);desk.event(6,127);desk.keys(0);assert desk.bpm()==7000
    desk.keys(TAP);desk.event(6,1);desk.keys(0);assert desk.bpm()==14000
  print('PASS',i,'A' if key==m.A else 'B','hint',hint,'3s',a,'release',result,'MIDI',locked,flush=True)
if __name__=='__main__':check()
