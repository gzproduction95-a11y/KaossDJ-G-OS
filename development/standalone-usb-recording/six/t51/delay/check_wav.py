"""Compare simultaneously captured line signals. No device or network access.

Usage: python3 check_wav.py stereo.wav
Channel 1 = Master left, channel 2 = phones left. Alternatively supply
two synchronous mono files, first Master then phones, with the same start.
"""
import argparse, json, math, random, struct, sys
from pathlib import Path
from tempfile import TemporaryDirectory

def decode(path):
    with Path(path).open('rb') as f:
        h=f.read(12)
        if h[:4]!=b'RIFF' or h[8:]!=b'WAVE':
            raise ValueError('请用普通 RIFF WAV 格式')
        fmt=audio=None
        while h:=f.read(8):
            kind,size=struct.unpack('<4sI',h)
            if kind==b'fmt ':
                fmt=f.read(min(size,40))
                f.seek(size-len(fmt),1)
            elif kind==b'data':
                audio=f.tell(),size
                f.seek(size,1)
            else:
                f.seek(size,1)
            f.seek(size%2,1)
            if audio and fmt:break
        if not audio or not fmt:
            raise ValueError('未找到 WAV 的 fmt 或 data 块')
        tag,ch,rate,_,stride,bits=struct.unpack_from('<HHIIHH',fmt)
        if tag==0xfffe:tag=struct.unpack_from('<H',fmt,24)[0]
        if ch not in (1,2) or stride!=ch*bits//8 or rate<8000 or rate>192000:
            raise ValueError('请用单声道或立体声 WAV，采样率 8–192 kHz')
        f.seek(audio[0])
        # Read only the first 15 seconds. Both sides must have the same offset.
        raw=f.read(min(audio[1],rate*stride*15))
        if len(raw)%stride:raise ValueError('WAV 数据不完整')
        if (tag,bits)==(1,24):
            values=[int.from_bytes(raw[i:i+3],'little',signed=True)/8388608 for i in range(0,len(raw),3)]
        else:
            encoding={(1,16):'h',(1,32):'i',(3,32):'f',(3,64):'d'}.get((tag,bits))
            if not encoding:raise ValueError('只支持 16/24/32 位 PCM、32/64 位浮点 WAV')
            scale=(1<<(bits-1)) if tag==1 else 1
            values=[v[0]/scale for v in struct.iter_unpack('<'+encoding,raw)]
        if not all(map(math.isfinite,values)):raise ValueError('WAV 含无法识别的数值')
        return rate,[values[c::ch] for c in range(ch)]

try:
    from math import sumprod as dot
except ImportError:
    def dot(a,b):return sum(x*y for x,y in zip(a,b))

def estimate(mast,hp,rate,max_ms=50):
    n=min(len(mast),len(hp))
    lag=round(max_ms*rate/1000)
    w=min(2048,rate//24)
    if n<2*lag+5*w:raise ValueError('请给至少一秒相同起点的双路录音')
    step=(n-2*lag-w)//5
    rows=[]
    for i in range(5):
        # Use one high-energy excerpt per fifth, tolerate unequal gains.
        ix=max(range(lag+i*step,lag+(i+1)*step,w),key=lambda p:dot(hp[p:p+w],hp[p:p+w]))
        ref=hp[ix:ix+w]
        mean=sum(ref)/w
        ref=[x-mean for x in ref]
        energy=dot(ref,ref)
        if energy/w<1e-10:continue
        samples=mast[ix-lag:ix+w+lag]
        if max(map(abs,samples))<1e-5:continue
        scores=[]
        a=sum(samples[:w]);b=dot(samples[:w],samples[:w])
        for j in range(2*lag+1):
            if j:
                old,new=samples[j-1],samples[j+w-1]
                a+=new-old;b+=new*new-old*old
            variance=b-a*a/w
            coef=dot(ref,samples[j:j+w])/math.sqrt(energy*variance) if variance>1e-10*w else 0
            scores.append(coef)
        k=max(range(len(scores)),key=lambda x:abs(scores[x]))
        second=max((abs(c) for j,c in enumerate(scores) if abs(j-k)>max(6,rate//2000)),default=0)
        good=abs(scores[k])>=0.65 and abs(scores[k])-second>=0.05 and 0<k<len(scores)-1
        rows.append(dict(start=ix,master_minus_phones_frames=k-lag,correlation=round(scores[k],5),
                         alternate=round(second,5),accepted=good))
    offsets=sorted(r['master_minus_phones_frames'] for r in rows if r['accepted'])
    ok=len(offsets)>=3 and offsets[-1]-offsets[0]<=2
    result={'sample_rate':rate,'stable':ok,'windows':rows}
    if ok:
        value=offsets[len(offsets)//2]
        result.update(master_minus_phones_frames=value,ms=round(value*1000/rate,5),
                      spread_frames=offsets[-1]-offsets[0])
    return result

def analyse(files,max_ms=50):
    rate,a=decode(files[0])
    if len(files)==1 and len(a)==2:
        master,phones=a
    elif len(files)==2:
        rate2,b=decode(files[1])
        if rate2!=rate:raise ValueError('请用采样率相同的两个文件')
        master,phones=a[0],b[0]
    else:raise ValueError('请用一个双声道文件或两个同起点的文件')
    return estimate(master,phones,rate,max_ms)

def selftest():
    rate=48000
    rng=random.Random(525)
    signal=[rng.uniform(-.5,.5) for _ in range(rate+4096)]
    def write(path,values,tag,bits):
        ch=len(values);stride=ch*bits//8
        raw=bytearray()
        for frame in zip(*values):
            for x in frame:
                raw+=struct.pack('<f',x) if tag==3 else int(x*(1<<(bits-1))).to_bytes(bits//8,'little',signed=True)
        path.write_bytes(struct.pack('<4sI4s4sIHHIIHH4sI',b'RIFF',36+len(raw),b'WAVE',b'fmt ',16,
                                      tag,ch,rate,rate*stride,stride,bits,b'data',len(raw))+raw)
    with TemporaryDirectory() as d:
        a,b=Path(d)/'a.wav',Path(d)/'b.wav'
        for offset,tag,bits,pair in [(0,1,16,False),(1,1,24,False),(228,3,32,True),(-29,1,32,True),(1783,3,32,False)]:
            hp=signal[2048:2048+rate]
            master=[-x*.38+.02+rng.uniform(-.005,.005) for x in signal[2048-offset:2048+rate-offset]]
            write(a,[master] if pair else [master,hp],tag,bits)
            if pair:write(b,[hp],tag,bits)
            out=analyse([a,b] if pair else [a])
            assert out.get('master_minus_phones_frames')==offset,out
        for v in ([0.0]*rate,[math.sin(2*math.pi*i/48) for i in range(rate)]):
            assert not estimate(v,v,rate)['stable']
        assert not estimate(hp,signal[2000:18000]+signal[2020:34020]+signal[2030:18030],rate)['stable']
    print('PASS WAV timing, 5 exact offsets with gain, inversion and noise. Rejected silence, periodic and drifting inputs.')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files',nargs='*')
    parser.add_argument('--selftest',action='store_true')
    parser.add_argument('--json',action='store_true')
    parser.add_argument('--max-ms',type=int,default=50,choices=range(1,501),metavar='1..500')
    args=parser.parse_args()
    if args.selftest:selftest();sys.exit()
    if len(args.files) not in (1,2):parser.error('需要一个立体声文件或两个同起点文件')
    try:out=analyse(args.files,args.max_ms)
    except (ValueError,struct.error,OSError) as err:parser.error(str(err))
    if args.json:print(json.dumps(out,indent=2))
    elif out['stable']:
        ms=out['ms']
        print(f"Master 比耳机{'晚' if ms>0 else '早'} {abs(ms):.3f} 毫秒，差 {abs(out['master_minus_phones_frames'])} 帧" if ms else 'Master 与耳机的录音在采样精度下同步')
        print('五段中通过检查的结果相差最多',out['spread_frames'],'帧')
    else:print('两路录音没有稳定的唯一时间差。请确认录的是同一段音乐、起点相同，避免只录单一持续音。')
    if not out['stable']:sys.exit(2)
