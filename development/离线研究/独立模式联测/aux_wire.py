"""Two-link transport feasibility only. No peripheral accesses or installable image."""
from struct import pack, unpack_from
import random, zlib
from envlab import ROOT


# Assumed clocks from PLL configuration, not frequency counter measurements.
DSP=129024000
MCU=80000000
N=48
def rates():
    for dv in (258,4,3):
        b=DSP/(16*dv)
        m=round(MCU*4/(31250 if dv==258 else b))
        tx=MCU*4/m
        print('DSP divisor',dv,b,'baud; MCU divisor',divmod(m,64),tx,'baud, mismatch ppm',round(1e6*(tx/b-1)))
    assert abs(DSP/(16*258)-31250)<10
    assert abs((MCU*4/119)/(DSP/48)-1)<.001

# Zero-free packet with single trailing zero delimiter, guaranteed length for <=253 bytes.
def enc(s):
    assert len(s)<=253
    return b''.join(bytes([1+len(w)])+w for w in s.split(b'\0'))+b'\0'
def dec(s):
    if not s or 0 in s:return None
    result=[]
    while s:
        n=s[0]
        if n>len(s):return None
        result.append(s[1:n])
        s=s[n:]
    return b'\0'.join(result)

# Each group of 4 frames carries a 16-bit count in A's low two bits per channel.
# A's removed bits travel alongside the headphone audio. B is untouched.
def send(seq,audio,cmd):
    assert len(cmd)<=8 and len(audio)==16*N
    lane=bytearray()
    patch=bytearray()
    hp=bytearray()
    for i in range(N):
        offset=i*16
        w=bytearray(audio[offset:offset+12])
        hp.extend(audio[offset+12:offset+16])
        tag=((12*seq+i//4)>>(4*(i%4)))&15
        restore=(w[0]&3)|((w[3]&3)<<2)
        if i%2:patch[-1]|=restore<<4
        else:patch.append(restore)
        w[0]=w[0]&252|tag&3
        w[3]=w[3]&252|tag>>2
        lane.extend(w)
    body=pack('<IB8s',seq,len(cmd),cmd)+patch+hp
    pkt=enc(body+pack('<I',zlib.crc32(body,zlib.crc32(lane))))
    assert len(pkt)==235
    return bytes(lane),pkt

def match(seq,lane,wire):
    if len(lane)!=576 or len(wire)!=235 or wire[-1]!=0:return None
    raw=dec(wire[:-1])
    if not raw or len(raw)!=233:return None
    index,n,cmd=unpack_from('<IB8s',raw)
    if index!=seq or n>8 or zlib.crc32(raw[:-4],zlib.crc32(lane))!=unpack_from('<I',raw,229)[0]:return None
    audio=bytearray()
    for i in range(N):
        w=bytearray(lane[12*i:12*i+12])
        tag=((12*seq+i//4)>>(4*(i%4)))&15
        if (w[0]&3)|((w[3]&3)<<2)!=tag:return None
        restore=(raw[13+i//2]>>(4*(i%2)))&15
        w[0]=w[0]&252|restore&3
        w[3]=w[3]&252|restore>>2
        audio.extend(w)
        audio.extend(raw[37+i*4:41+i*4])
    return bytes(audio),cmd[:n]

def check():
    rates()
    rng=random.Random(2416)
    for i in range(10000):
        seq=(i-10)&0xffffffff
        data=bytes(768) if i==0 else b'\xff'*768 if i==1 else rng.randbytes(768)
        ctrl=rng.randbytes(i%9)
        lane,wire=send(seq,data,ctrl)
        assert match(seq,lane,wire)==(data,ctrl)
        assert match((seq+1)&0xffffffff,lane,wire) is None
        if i>0:assert match(seq,last,wire) is None
        last=lane
    for k in range(len(lane)+len(wire)):
        for bit in range(8):
            x=bytearray(lane+wire)
            x[k]^=1<<bit
            assert match(seq,x[:576],x[576:]) is None
    print('PASS 480000 frames 24/24/24/24/16/16 and control, wrap, swaps, 6488 single-bit faults')
    # Test delimiter recovery after every one-byte omission and insertion.
    nxt=send(seq+1,data,ctrl)
    third=send(seq+2,data,ctrl)
    for j in range(len(wire)):
        for damaged in (wire[:j]+wire[j+1:],wire[:j]+b'\0'+wire[j:]):
            words=(damaged+nxt[1]+third[1]).split(b'\0')[:-1]
            assert match(seq+2,third[0],words[-1]+b'\0')==(data,ctrl)
            assert not any(match(seq,lane,w+b'\0') for w in words[:-1] if w!=wire[:-1])
    print('PASS 470 insertion/loss positions, framing recovered by second intact packet')
    # Service model. Assumes side link can start 2ms before primary playout.
    # Budget 8 bytes/ms for control. 8N1, conservative slow-end clock, burst stall.
    for div in (3,4):
        t=0
        worst=miss=0
        for j in range(60000):
            stall=rng.randrange(0,80001)+(300000 if j%107==0 else 0)
            t=max(t,j*1000000)+stall+round(1e9*2350*16*div/DSP/.999)
            delay=t-j*1000000
            worst=max(worst,delay)
            miss+=delay>2000000
        print('60s queue, divisor',div,'max us',worst/1000,'late',miss)
        assert (miss==0)==(div==3)
if __name__=='__main__':check()
