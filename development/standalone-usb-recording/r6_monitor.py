"""Read bounded DSP and TM4C samples without claiming the USB audio interface."""
from argparse import ArgumentParser
from datetime import datetime
from json import dumps
from pathlib import Path
from struct import iter_unpack, unpack_from
from math import log10
from time import monotonic, sleep
from uuid import uuid4
from master_monitor import USBConnection, CODE, INDEX, SIZES, snapshot, diagnosis, save_new

RAW_PAGES = (
    ('SSI2 收缓冲 0',0x20001cac), ('SSI2 收缓冲 1',0x20001c8c),
    ('SSI0 收缓冲 0',0x20001c6c), ('SSI0 收缓冲 1',0x20001c4c),
    ('SSI2 发缓冲 0',0x20001ccc), ('SSI2 发缓冲 1',0x20001cec),
    ('SSI0 发缓冲 0',0x20001d0c), ('SSI0 发缓冲 1',0x20001d2c),
    ('USB 缓冲 0',0x2000041a), ('USB 缓冲 1',0x20000540), ('USB 缓冲 2',0x20000666),
)


def unpack_reply(packet):
    if len(packet)!=24 or packet[:3]!=b'\xb6\x72\x4d' or packet[18:20]!=b'\xb6\x74' or packet[21:23]!=b'\xb6\x75':
        return None
    phase=packet[-1]
    if phase>127:
        return None
    check=phase
    value=0
    for n in range(5):
        index=3+3*n
        digit=packet[index+2]
        if packet[index:index+2]!=b'\xb6\x73' or digit>(15 if n==4 else 127):
            return None
        value|=digit<<(7*n)
        check^=digit
    return (phase,value) if check==packet[20] else None


class Trace:
    def __init__(self, profile='KDR6'):
        self.profile=profile
        self.size=89 if profile=='KDR9' else 33
        self.seed=0
        self.started=False
        self.words={}

    @property
    def complete(self):
        return self.started and len(self.words)==self.size

    def feed(self, page):
        seed,_,fill=unpack_from('<3I',page)
        if seed!=self.seed:
            self.seed=seed
            self.started=False
            self.words.clear()
        if fill or not seed:
            return
        reply=unpack_reply(page[16:40])
        if reply is None:
            return
        phase,value=reply
        if self.profile=='KDR9':
            if not (33<=phase<=63 or 70<=phase<=127):
                return
            index=phase-(33 if phase<=63 else 39)
        else:
            index=phase-80
        if index==0:
            self.started=value==seed
            if not self.started:
                self.words.clear()
        if not self.started or not 0<=index<self.size:
            return
        if index in self.words and self.words[index]!=value:
            self.started=False
            self.words.clear()
            return
        self.words[index]=value


def ssi(raw, *, receive=False):
    decoded=[]
    for i,(high,low) in enumerate(iter_unpack('<HH',raw)):
        if (high>>14,low>>14)!=(i%2,2+i%2):
            return None
        # The factory RX unpacker drops a spare nibble above its 24-bit PCM.
        # TX stores its 24-bit audio left-aligned in the 28 available bits.
        packed=((high&0x3fff)<<14)|(low&0x3fff)
        pcm=(packed&0xffffff) if receive else packed>>4
        decoded.append(pcm-0x1000000 if pcm&0x800000 else pcm)
    return decoded


def peak(samples):
    amplitude=max((abs(s) for s in samples),default=0)
    return '静音' if amplitude==0 else f'{20*log10(amplitude/(1<<23)):.1f} dBFS'


def marker(samples, expected_seed):
    """Compare the 24-bit left gain and right token/check word in each frame."""
    if len(samples)!=8:
        return None
    pairs=list(zip(samples[::2],samples[1::2]))
    first=pairs[0][0]
    if not -32768<=first<=32767 or any(left!=first for left,_ in pairs):
        return None
    token=0
    for left,right in pairs:
        digit=(right>>16)&255
        if (right&65535)^((digit<<8)|(digit^255)) != (left&65535):
            return None
        token=(token<<8)|digit
    rotated=[int.from_bytes(expected_seed.to_bytes(4,'big')[i:]+expected_seed.to_bytes(4,'big')[:i],'big')
             for i in range(1,4)]
    return dict(gain=first,token=token,expected=expected_seed,match=token==expected_seed,
                rotations=[i for i,ref in enumerate(rotated,1) if ref==token])


def report_dsp(trace):
    if not trace.complete:
        return None
    words=trace.words
    def signed(v):
        return (v-(1<<32) if v&(1<<31) else v)>>8
    def select(start, slot):
        return [signed(words[start+4*i+j]) for i in range(4) for j in (slot,slot+2)]
    streams={'A 原始输入':select(17,1),'B 原始输入':select(1,1),
             'A 主控回传':select(1,0),'B 主控回传':select(17,0)}
    if trace.profile=='KDR9':
        ranges=(('Master 旋钮前',33,41),('Master 旋钮后',41,49),
                ('DSP 发往主控',49,57),('Deck A 混音工作缓冲',57,65),
                ('Deck B 混音工作缓冲',65,73),('Deck A 备用工作缓冲首帧',85,87),
                ('Deck B 备用工作缓冲首帧',87,89))
        for key, start, end in ranges:
            streams[key]=[signed(words[i]) for i in range(start,end)]
    result=dict(pcm24=streams,markers={key:marker(streams[key],trace.seed)
                                      for key in ('A 主控回传','B 主控回传')})
    if trace.profile=='KDR9':
        names=('master_target','master_smoothed','effect_route','crossfade_a','crossfade_b',
               'history_flags','deck_a_hold_q13','delay_frames','warmup_left','dry_frames',
               'frame_countdown','last_marker')
        result.update(state=dict(zip(names,(words[i] for i in range(73,85)))),
                      rolling_markers={key:marker(streams[key],words[84])
                                       for key in ('A 主控回传','B 主控回传')},
                      peaks24={key:peak(samples) for key,samples in streams.items()},
                      tx_equals_pre_master=streams['DSP 发往主控']==streams['Master 旋钮前'],
                      pre_equals_post_master=streams['Master 旋钮前']==streams['Master 旋钮后'])
    return result


def collect(get, seconds, *, profile='KDR6'):
    header_size=4 if profile=='KDR9' else 12
    header=get(0,header_size)
    if header[:4]!=profile.encode('ascii'):
        raise ValueError(f'请普通开机，确认当前运行的是 {profile[2:]}。')
    frozen_dsp=profile in ('KDR6','KDR9')
    previous=None
    trace=Trace(profile)
    snapshots=[]
    started=monotonic()
    next_panel=started
    try:
        while monotonic()-started<seconds:
            page=get(1,60)
            if frozen_dsp:
                trace.feed(page)
            state=unpack_from('<II',page)
            now=monotonic()
            if now>=next_panel or state!=previous:
                previous=state
                def status(n):
                    if n==0 and header_size==4:
                        return header+bytes(8)
                    return page if n==1 else get(n,SIZES[n])
                row=snapshot(status,r6=True)
                buffers=[get(i,32) for i in range(12,23)]
                pcm=[ssi(b,receive=i<4) for i,b in enumerate(buffers[:8])]
                row['rx']=[int(any(any(p or ()) for p in pcm[i:i+2])) for i in (0,2)]
                row['tx']=[int(any(any(p or ()) for p in pcm[i:i+2])) for i in (4,6)]
                row['usb_slots']=[int(any(b)) for b in buffers[8:]]
                row['reply_hex']=page[16:40].hex()
                snapshots.append(dict(ms=round(1000*(now-started)),state=row,
                                      buffers={name:raw.hex() for (name,_),raw in zip(RAW_PAGES,buffers)},
                                      ssi_pcm24=dict(zip((name for name,_ in RAW_PAGES[:8]),pcm))))
                levels=[peak(s for block in pcm[i:i+2] for s in (block or ())) if any(pcm[i:i+2])
                        else '未解码' for i in (0,2)]
                progress=f" · DSP {len(trace.words)}/{trace.size}" if frozen_dsp else ''
                print(f"阶段 {row['phase']} · SSI2 {levels[0]} · SSI0 {levels[1]}"
                      f"{progress} · USB {row['usb_slots']}",flush=True)
                next_panel=now+0.6
            sleep((0.004 if not trace.complete else 0.25) if frozen_dsp else 0.01)
    except KeyboardInterrupt:
        pass
    except (RuntimeError,OSError) as exc:
        if not snapshots:
            raise
        return trace,snapshots,str(exc)
    return trace,snapshots,None


def main():
    p=ArgumentParser()
    p.add_argument('--seconds',type=int,default=12)
    versions=p.add_mutually_exclusive_group()
    versions.add_argument('--r7',action='store_true')
    versions.add_argument('--r8',action='store_true')
    versions.add_argument('--r9',action='store_true')
    args=p.parse_args()
    if not 1<=args.seconds<=120:
        p.error('采样时间须为 1 到 120 秒')
    stamp=datetime.now().astimezone()
    profile='KDR9' if args.r9 else 'KDR8' if args.r8 else 'KDR7' if args.r7 else 'KDR6'
    with USBConnection() as dev:
        def get(i,n):
            data=dev._vendor_in(CODE,i,INDEX,n,f'读取 {profile[2:]} 状态',report_transient=True)
            if not data or len(data)!=n:
                raise RuntimeError(f'第 {i} 页未返回完整数据。')
            return data
        trace,snapshots,error=collect(get,args.seconds,profile=profile)
    if not snapshots:
        p.exit(1,'没有读到任何快照。\n')
    result=dict(format='KDJ-'+profile[2:]+'-1',time=stamp.isoformat(),error=error,seed=trace.seed or snapshots[-1]['state']['seed'],
                dsp_complete=trace.complete,dsp_words=trace.words,dsp=report_dsp(trace),host=snapshots)
    path=(Path(__file__).resolve().parents[1]/("固件交付/KDP8-"+profile[2:]))/f'探针-{stamp:%Y%m%d-%H%M%S}-{uuid4().hex[:6]}.json'
    save_new(path,dumps(result,ensure_ascii=False,indent=2).encode())
    print(diagnosis([x['state'] for x in snapshots])[1])
    print('已保存',path)
    if profile=='KDR9' and result['dsp'] is not None:
        for key, level in result['dsp']['peaks24'].items():
            print(f'{key}  {level}')
    if profile in ('KDR6','KDR9') and not trace.complete:
        print('DSP 快照不完整。报告里仍保存了主控数据和已收到的 DSP 片段。')
    if error:
        p.exit(1,error+'\n')


if __name__=='__main__':
    main()
