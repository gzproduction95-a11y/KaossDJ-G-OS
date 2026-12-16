"""On-demand T4 snapshots. Only a fixed USB vendor IN request is used."""
from datetime import datetime
from pathlib import Path
from time import sleep, monotonic
from struct import unpack_from,unpack
from uuid import uuid4
from math import log10
import argparse,json,sys
from read_spi_diagnostic import USBConnection,save_new

SIGNATURE=b'KDT4'
PAGES=(0,0x4a00,0x4a00,0x4a34,0x315c,0x3200,0xe70,0x2b4c,0x41a,0x540,0x666,
       0x1cac,0x1c8c,0x1c6c,0x1c4c,0x1ccc,0x1cec,0x1d0c,0x1d2c)
def checked(get):
    h=get(0)
    if not h or len(h)!=40 or h[:4]!=SIGNATURE or unpack_from('<18H',h,4)!=PAGES[1:]:
        raise RuntimeError('没有读到 T4 诊断标识。请用 Standalone 普通或六路开机，别按 A+B。')

def word(packet):
    if len(packet)!=24 or packet[:3]!=b'\xb6\x72M' or packet[18:20]!=b'\xb6\x74' or packet[21:23]!=b'\xb6\x75':
        return
    phase=packet[23]
    if not (33<=phase<=63 or 70<=phase<=127):return
    chk=phase
    value=0
    for k in range(5):
        p=3+3*k
        x=packet[p+2]
        if packet[p:p+2]!=b'\xb6\x73' or x>(15 if k==4 else 127):return
        value|=x<<(7*k)
        chk^=x
    if packet[20]==chk:
        return phase-(33 if phase<64 else 39),value

def collect(pages,progress=None):
    # A session token and a generation word anchor every fragment set.
    seed=None
    generation=None
    parts={}
    framed=False
    for page in pages:
        if not page or len(page)!=40:continue
        s,phase,fill=unpack_from('<3I',page)
        if seed is None:seed=s
        if s!=seed or not s or phase!=3:
            raise RuntimeError('音频会话已中断或重启，丢弃未完成的快照。')
        if fill:continue
        result=word(page[16:])
        if result is None:continue
        i,value=result
        if i==0:
            if value!=s:raise RuntimeError('收到其他会话的帧。')
            framed=True
            continue
        if not framed:continue
        if i==1:
            if generation!=value:
                generation=value
                parts={0:s}
        if generation is None:continue
        if i in parts and parts[i]!=value:
            raise RuntimeError('同一快照内数据不一致，已放弃拼接。')
        if i not in parts:
            parts[i]=value
            if progress:progress(len(parts))
        if len(parts)==89:return [parts[i] for i in range(89)]
    raise RuntimeError('探针只收齐了 %d/89 项，请保持音频接口持续工作后再读。'%len(parts))

def sample(value):
    return (value-(1<<32) if value>=1<<31 else value)>>8

def peak(samples):
    high=max(abs(x) for x in samples)
    return round(20*log10(high/(1<<23)),2) if high else None

def decode(w):
    if len(w)!=89:raise ValueError('不完整的 DSP 快照')
    pairs={}
    for n,start,offset in (('A_RCA',11,1),('B_RCA',3,1),('A_link',3,0),('B_link',11,0)):
        pairs[n]=[sample(w[start+offset+2*j]) for j in range(4)]
    for label,k in (('Master_pre',19),('Master_post',27),('to_MCU',35),('Deck_A',43),('Deck_B',51),('headphones',59)):
        pairs[label]=[sample(x) for x in w[k:k+8]]
    if w[68]==1 and not w[70]:
        for label,k in [('FX52',71),('FX75',73)]:
            pairs[label]=[sample(x) for x in w[k:k+2]]
    scored=w[76]>=570 and not w[81]
    return dict(generation=w[1],cycles=w[2],pre_equals_tx=pairs['Master_pre']==pairs['to_MCU'],
                dual_active=bool(w[68]),program=w[69],loading=bool(w[70]),
                btt=dict(samples=w[78],spectra=w[76],last_bpm=w[82]/100,hint=w[83]/100 if w[78] else None,scoring=bool(w[81]),score=w[84] if scored else None,reject_word=w[85] if scored else None,candidate=w[86]/100 if scored else None),
                levels_dbfs={n:peak(x) for n,x in pairs.items()},pcm24=pairs,raw_words=w)

def cpu(get):
    pages={k:get(k) for k in range(2,len(PAGES))}
    if not all(v and len(v)==40 for v in pages.values()):raise RuntimeError('主控状态读取不完整。')
    session,phase,fill=unpack_from('<3I',pages[2])
    clock=pages[4];t=pages[5]
    ring=pages[7]
    produced,used=unpack_from('<II',ring,4)
    return dict(session=session,phase=phase,fill=fill,
        source_mask=clock[20],clock_mode=clock[23],clock_bpm=unpack_from('<H',clock,12)[0]/100,
        midi_running=bool(clock[17]),pulse=clock[15],bpm=unpack_from('<H',pages[6],36)[0]/100,
        program=pages[6][1]+1,btt_deck=t[0],btt_blocks=unpack_from('<I',t,4)[0],
        btt_result=unpack_from('<I',t,32)[0]/100,btt_command=unpack_from('<I',t,36)[0],
        playback_queue_frames=(produced-used)&0xffffffff,primed=bool(ring[12]),
        usb_record_head=[v[:30].hex() for v in (pages[8],pages[9],pages[10])],
        pages={hex(PAGES[k]):v.hex() for k,v in pages.items()})

def one(get,seconds=12):
    checked(get)
    report={'version':'T4','time':datetime.now().astimezone().isoformat(),'mcu':cpu(get)}
    state=report['mcu']
    print('主控已连接。效果号 %d，当前速度 %.2f BPM，播放队列 %d 帧。'%(state['program'],state['bpm'],state['playback_queue_frames']))
    if not state['session'] or state['phase']!=3:
        report['note']='未处于稳定录放状态。此次仅保存主控。要抓 DSP，请在 Live 选 KAOSS DJ 作为输入，并保持音频开启。'
        return report
    print('保持音乐播放，正在请求 DSP 快照。')
    trigger=get(1)
    if not trigger or unpack_from('<2I',trigger)!=(state['session'],3):
        raise RuntimeError('申请快照时音频会话发生变化。')
    def stream():
        stop=monotonic()+seconds
        sleep(.070)
        while monotonic()<stop:
            row=get(2)
            if row and unpack_from('<I',row)[0]!=state['session']:
                raise RuntimeError('申请后会话已改变。')
            yield row
            sleep(.003)
    def update(n):
        if n%10==0 or n==89:print('已接收 %d / 89'%n,flush=True)
    try:
        report['dsp']=d=decode(collect(stream(),update))
        for label,k in [('Deck A','Deck_A'),('Deck B','Deck_B'),('第一级','FX52'),('第二级','FX75'),('耳机','headphones'),('Master 前','Master_pre'),('Master 后','Master_post'),('送回主控','to_MCU')]:
            if k not in d['levels_dbfs']:continue
            value=d['levels_dbfs'][k]
            print(label, '这几帧为零' if value is None else '%.1f dBFS'%value)
        print('同一组样本中，Master 前和送往主控的数据','一致' if d['pre_equals_tx'] else '有差异')
        report['mcu_end']=cpu(get)
    except RuntimeError as exc:report['note']=str(exc)
    return report

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--self-test',action='store_true')
    ap.add_argument('--output',type=Path,default=Path.cwd())
    a=ap.parse_args()
    if a.self_test:
        from struct import pack
        checked(lambda _:SIGNATURE+pack('<18H',*PAGES[1:]))
        assert decode([0]*89)['pre_equals_tx']
        print('PASS T4 reader self-test, no USB open')
        return
    with USBConnection() as dev:
        def get(k):
            if not 0<=k<len(PAGES):raise ValueError('不支持此页')
            return dev._vendor_in(0xe7,k,0x3400,40,'T4 读取',report_transient=True)
        data=one(get)
    if 'note' in data:print(data['note'])
    a.output.mkdir(exist_ok=True,parents=True)
    target=a.output/('T4-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid4().hex[:6]+'.json')
    save_new(target,json.dumps(data,ensure_ascii=False,indent=2).encode())
    print('已保存',target)
    if 'dsp' not in data:return 2
if __name__=='__main__':
    try:sys.exit(main())
    except (RuntimeError,TimeoutError,OSError,ValueError) as err:sys.exit(str(err))
