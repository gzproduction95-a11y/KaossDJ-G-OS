"""Offline two-link receiver model. No shared start index, DMA or physical ports."""
from aux_wire import dec,match
from struct import unpack_from
from collections import deque

MASK=0xffffffff
def marker(seq):
    return bytes((12*seq>>shift)&15 for shift in (0,4,8,12))

class Join:
    """Input is frame-aligned for SSI, byte-aligned for UART. Both may start mid-record."""
    def __init__(self,decode=match,control=None):
        self.control=control
        self.decode=decode
        self.audio=bytearray()
        self.tags=bytearray()
        self.pos=0
        self.pending=deque(maxlen=3)
        self.partial=bytearray()
        self.overflow=False
        self.last=None
        self.lock=False
        self.epoch=0
        self.synced=False
        self.out=[]
        self.peak=0
    def fault(self):
        self.epoch+=1
        self.lock=self.synced=False
    def confirm_state(self,epoch):
        # Simulates independent confirmation of a full control-state refresh.
        if self.lock and epoch==self.epoch:
            self.synced=True
            return True
        return False
    def uart(self,chunk):
        for b in chunk:
            if b:
                if len(self.partial)<234:self.partial.append(b)
                else:self.overflow=True
                continue
            buf=bytes(self.partial)
            self.partial.clear()
            body=dec(buf) if len(buf)==234 and not self.overflow else None
            self.overflow=False
            if not body or len(body)!=233 or body[4]>8:
                self.fault()
                continue
            seq=unpack_from('<I',body)[0]
            if self.last and not 0<((seq-self.last[0])&MASK)<0x80000000:continue
            if len(self.pending)==3:self.fault()
            self.pending.append((seq,buf+b'\0',self.pos))
            self.peak=max(self.peak,len(self.pending))
            self.scan()
    def ssi(self,chunk):
        assert 0<len(chunk)<=48 and len(chunk)%12==0
        self.pos+=len(chunk)//12
        self.audio.extend(chunk)
        self.tags.extend((chunk[i]&3)|((chunk[i+3]&3)<<2) for i in range(0,len(chunk),12))
        del self.tags[:-100]
        del self.audio[:-1200]
        if self.last and self.lock and self.pos-self.last[1]>148:self.fault()
        self.scan()
    def scan(self):
        for item in list(self.pending):
            seq,wire,at=item
            if self.pos-at>144 or self.last and not 0<((seq-self.last[0])&MASK)<0x80000000:
                self.pending.remove(item)
                continue
            start=self.tags.find(marker(seq),0,len(self.tags)-44)
            while 0<=start<=len(self.tags)-48:
                end=self.pos-len(self.tags)+start+48
                lane=bytes(self.audio[start*12:start*12+576])
                decoded=self.decode(seq,lane,wire)
                if decoded is not None:
                    self.pending.remove(item)
                    if self.last and end<=self.last[1]:break
                    continuous=self.last and ((seq-self.last[0])&MASK)==1 and end-self.last[1]==48
                    if not continuous:self.fault()
                    self.last=seq,end
                    if continuous:
                        self.lock=True
                        audio,ctrl=decoded
                        if self.control is not None:ctrl=self.control(self,seq,ctrl)
                        self.out.append((seq,audio,ctrl if self.synced else b''))
                    break
                start=self.tags.find(marker(seq),start+1,len(self.tags)-44)
