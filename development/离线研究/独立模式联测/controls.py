"""Host-side interaction prototype. All times use 48 kHz sample positions."""
from statistics import median
from collections import deque
from fractions import Fraction
RATE=48000
MODES=('Aut','In','Out','OFF')
def choose(x,ref):
    if ref is None or x<=0:return x
    near=min((x/2,x,x*2),key=lambda v:abs(v-ref))
    return near if abs(near-ref)<=.12*ref and 40<=near<=300 else x

class Desk:
    def __init__(self,boot='Standalone',bpm=120):
        self.enabled=boot=='Standalone'
        self.mode=self.preview='Aut'
        self.local=bpm
        self.external=None
        self.fx=[self.enabled]*2
        self.fx_led=self.fx.copy()
        self.usb=[False]*2
        self.keys=set()
        self.spent=None
        self.events=[]
        self.taps=[]
        self.scan_ref=self.previous=None
        self.show_until=-1
        self.measuring=self.candidate=None
        self.intervals=deque(maxlen=24)
        self.last_clock=None
        self.playing=False
        self.phase=None
        self.pending=None
        self.active=False
        self.program=67
        self.xy=(0,0)
        self.hold=False
        self.next_out=None
        self.out_count=0
        self.scheduled=None

    @property
    def tempo(self):return self.external or self.local

    def change(self,m):
        if self.mode==m:return
        self.mode=self.preview=m
        self.last_clock=self.phase=self.external=self.pending=self.next_out=None
        self.intervals.clear()
        self.playing=False
        self.out_count=0
        if self.scheduled is not None:self.local,self.scheduled=self.scheduled,None

    def set_tempo(self,bpm):
        if 40<=bpm<=300 and self.external is None:
            if self.mode=='Out' and self.next_out is not None:self.scheduled=bpm
            else:self.local=bpm

    def estimate(self,value):
        if self.measuring is None:return
        x=choose(value,self.scan_ref)
        # Adjacent high-tempo bins can be more than 1 BPM apart.
        tolerance=max(1,x*.01) if self.scan_ref and abs(self.scan_ref-x)<=.08*x else 1
        self.measure(x,self.previous is not None and abs(self.previous-x)<=tolerance)
        self.previous=x

    def measure(self,value,reliable):
        if self.measuring is not None and reliable and 40<=value<=300:
            self.candidate=value

    def key(self,k,down,t):
        if not self.enabled or (k in self.keys)==down:return
        if down:
            self.keys.add(k)
            if self.spent=='clock' and 'mode' in self.keys and k=='tap':
                self.preview=MODES[(MODES.index(self.preview)+1)%4]
                return
            if self.spent:return
            if 'mode' in self.keys and k in ('tap','A','B'):
                if k=='tap':
                    self.spent='clock'
                    self.preview=MODES[(MODES.index(self.mode)+1)%4]
                else:
                    self.spent='input'
                    i='AB'.index(k)
                    self.usb[i]=not self.usb[i]
            elif k in ('A','B') and 'tap' in self.keys:
                self.spent='scan'
                self.measuring=k
                self.scan_ref=self.previous=None
                if len(self.taps)>=4 and 0<=t-self.taps[-1]<=RATE*3:
                    gaps=[b-a for a,b in zip(self.taps[-4:],self.taps[-3:])]
                    gap=median(gaps)
                    if all(abs(x-gap)<=.15*gap for x in gaps):
                        self.scan_ref=60*RATE/gap
                self.candidate=None
            elif k in ('A','B'):self.events.append((t,'mute',k))
            elif k=='tap':
                self.tap_start=t
                self.show_until=t+RATE*3
            elif k in ('fxA','fxB'):
                i='AB'.index(k[-1])
                self.fx_led[i]=self.fx[i]=not self.fx[i]
        else:
            self.keys.remove(k)
            if k=='mode' and self.spent=='clock':self.change(self.preview)
            if self.measuring and k in (self.measuring,'tap'):
                if self.candidate is not None:
                    if self.external is not None:self.local=self.candidate
                    else:self.set_tempo(self.candidate)
                self.measuring=self.scan_ref=self.previous=None
                self.show_until=t+RATE*3
            if k=='tap' and not self.spent:
                self.show_until=t+RATE*3
                if t-self.tap_start<RATE//3:
                    if self.taps and not RATE//5<=self.tap_start-self.taps[-1]<=RATE*1.5:self.taps=[]
                    self.taps=(self.taps+[self.tap_start])[-5:]
                    if len(self.taps)>1:
                        self.set_tempo(60*RATE/median([b-a for a,b in zip(self.taps,self.taps[1:])]))
                else:self.taps=[]
            if self.spent:self.taps=[]
            if not self.keys:self.spent=None

    def turn(self,d,t):
        if not self.enabled or self.spent or d==0:return
        if 'tap' in self.keys:
            self.spent='scale'
            self.set_tempo(self.local*(2 if d>0 else .5))
            self.show_until=t+RATE*3
        elif t<=self.show_until:self.set_tempo(self.local+d)
        else:self.select(1+(self.program-1+d)%120)

    def select(self,p):
        self.program=p
        self.pending=None
        self.active=False

    def align(self):
        return self.mode=='Out' or (self.playing and self.external and self.phase is not None)

    def touch(self,t,x,y,pressed=True):
        self.xy=(x,y)
        if not pressed:
            if not self.hold:
                self.pending=None
                if self.active:self.events.append((t,'off',self.xy))
                self.active=False
            return
        if self.active:self.events.append((t,'move',self.xy))
        elif 66<=self.program<=86 and self.align():self.pending=self.program
        else:self.trigger(t)

    def trigger(self,t):
        self.pending=None
        self.active=True
        self.events.append((t,'on',self.xy))

    def beat(self,t):
        if self.pending==self.program:self.trigger(t)

    def expire(self,t):
        if self.last_clock is not None and t-self.last_clock>RATE*2//5:
            if self.external is not None:self.local=self.external
            self.external=self.last_clock=self.phase=self.pending=None
            self.playing=False
            self.intervals.clear()

    def midi(self,t,status,spp=0):
        if not self.enabled or self.mode not in ('Aut','In'):return
        self.expire(t)
        if status==0xfa:
            self.playing=True
            self.phase=0
            self.pending=None
        elif status==0xfb:self.playing=True
        elif status==0xfc:self.playing=False; self.pending=None
        elif status==0xf2:self.phase=(spp*6)%24; self.pending=None
        elif status==0xf8:
            if self.last_clock is not None:
                delta=t-self.last_clock
                if delta<300:return
                if self.intervals and delta>1.65*median(self.intervals):
                    if self.external is not None:self.local=self.external
                    self.pending=self.phase=self.external=None
                    self.intervals.clear()
                else:self.intervals.append(delta)
            self.last_clock=t
            if len(self.intervals)==24:
                self.external=round(60*RATE/sum(self.intervals),2)
            if self.playing and self.phase is not None:
                if self.phase==0:self.beat(t)
                self.phase=(self.phase+1)%24

    def emit_until(self,t):
        out=[]
        if not self.enabled or self.mode!='Out':return out
        if self.next_out is None:self.next_out=Fraction(t)
        while self.next_out<=t:
            now=round(self.next_out)
            if self.out_count%24==0:
                if self.scheduled is not None:self.local,self.scheduled=self.scheduled,None
                self.beat(now)
            out.append((now,0xf8))
            self.out_count+=1
            self.next_out+=Fraction(120000,1)/Fraction(str(self.local))
        return out
