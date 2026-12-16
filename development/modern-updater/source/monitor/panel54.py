"""On-demand T5.4 snapshots. Only a fixed USB vendor IN request is used."""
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
        raise RuntimeError('没有读到兼容的 运行诊断标识。请用 Standalone 普通或六路开机，别按 A+B。')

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
    origin=None
    generation=None
    parts={}
    framed=False
    for page in pages:
        if not page or len(page)!=40:continue
        s,phase,fill=unpack_from('<3I',page)
        if seed is None:seed=s;origin=phase
        if s!=seed or phase!=origin or not s or phase not in (3,7):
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
    scored=w[76]>=570 and not w[81]
    return dict(fx=effect(w),generation=w[1],cycles=w[2],pre_equals_tx=pairs['Master_pre']==pairs['to_MCU'],
                master_raw=w[87],route_raw=w[88],
                btt=dict(samples=w[78],spectra=w[76],last_bpm=w[82]/100,hint=w[83]/100 if w[78] else None,scoring=bool(w[81]),score=w[84] if scored else None,reject_word=w[85] if scored else None,candidate=w[86]/100 if scored else None),
                levels_dbfs={n:peak(x) for n,x in pairs.items()},pcm24=pairs,raw_words=w)

def cpu(get):
    pages={k:get(k) for k in range(2,35)}
    if not all(v and len(v)==40 for v in pages.values()):raise RuntimeError('主控状态读取不完整。')
    session,phase,fill=unpack_from('<3I',pages[2])
    clock=pages[4];t=pages[5]
    ring=pages[7]
    produced,used=unpack_from('<II',ring,4)
    return dict(panel=panel(pages[19]),session=session,phase=phase,fill=fill,
        source_mask=clock[20],clock_mode=clock[23],clock_bpm=unpack_from('<H',clock,12)[0]/100,
        midi_running=bool(clock[17]),pulse=clock[15],bpm=unpack_from('<H',pages[6],36)[0]/100,
        program=pages[6][1]+1,btt_deck=t[0],btt_blocks=unpack_from('<I',t,4)[0],
        btt_result=unpack_from('<I',t,32)[0]/100,btt_command=unpack_from('<I',t,36)[0],
        playback_queue_frames=(produced-used)&0xffffffff,primed=bool(ring[12]),
        usb_record_head=[v[:30].hex() for v in (pages[8],pages[9],pages[10])],
        pages={hex((PAGES+EXTRA)[k]):v.hex() for k,v in pages.items()})

def one(get,seconds=12):
    checked(get)
    report={'version':'T5.4','time':datetime.now().astimezone().isoformat(),'mcu':cpu(get)}
    state=report['mcu']
    print('主控已连接。效果号 %d，当前速度 %.2f BPM，播放队列 %d 帧。'%(state['program'],state['bpm'],state['playback_queue_frames']))
    if not state['session'] or state['phase'] not in (3,7):
        report['note']='未处于稳定录放状态。此次仅保存主控。要抓 DSP，请在 Live 选 KAOSS DJ 作为输入，并保持音频开启。'
        return report
    print('保持音乐播放，正在请求 DSP 快照。')
    trigger=get(1)
    if not trigger or unpack_from('<2I',trigger)!=(state['session'],state['phase']):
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
        for label,k in [('Deck A','Deck_A'),('Deck B','Deck_B'),('耳机','headphones'),('Master 前','Master_pre'),('Master 后','Master_post'),('送回主控','to_MCU')]:
            if k not in d['levels_dbfs']:continue
            value=d['levels_dbfs'][k]
            print(label, '这几帧为零' if value is None else '%.1f dBFS'%value)
        print('同一组样本中，Master 前和送往主控的数据','一致' if d['pre_equals_tx'] else '有差异')
        report['mcu_end']=cpu(get)
    except RuntimeError as exc:report['note']=str(exc)
    return report

EXTRA=(0x49bc,0x49c8,0x28dc,0x1ba4,0x1bbc,0x1bd8,0x2a2e,0x2988,0x4350,0xe98,0xf00,0x3170,0x3228,0x1d54,0x2b24,0x4a08)
NAMES=['空闲','中央','左盘','右盘','左 Play','左 Sync','左 Cue','右 Play','右 Sync','右 Cue']
SLOTS=['左盘上','左盘右','左盘下','左盘左','右盘上','右盘右','右盘下','右盘左']+NAMES[4:]
def effect(w):
    owner=w[69]&255
    return dict(owner=owner,central=(w[68]>>8&255)+1,gate=bool(w[68]&4),hold=bool(w[68]&2),
        central_xy=[w[68]>>16&255,w[68]>>24],temporary=(w[70]&255)+1 if owner else None,
        loading=bool(w[70]&0xff0000),pending=bool(w[70]>>24),transitions=w[71],jobs=w[72],
        loads=w[73],committed=w[74]&255,xy=[w[74]>>8&255,w[74]>>16&255] if w[74] else None)
def panel(p):
    if not p or len(p)!=40 or p[0]>9 or any(x>86 for x in p[4:18]) or not all(p[4:12]):
        raise RuntimeError('未找到 T5.4 的面板数据。请确认普通 Standalone 开机且已装完两步。')
    return dict(owner=NAMES[p[0]],temporary=p[1],xy=list(p[2:4]),slots=dict(zip(SLOTS,p[4:18])),left=list(p[28:32]),right=list(p[32:36]))
def status(get):
    fx=panel(get(19))
    clock,face,ring=get(4),get(6),get(7)
    if not all(x and len(x)==40 for x in (clock,face,ring)):raise RuntimeError('连接中断')
    a,b=unpack_from('<II',ring,4)
    return dict(time=datetime.now().astimezone().isoformat(timespec='milliseconds'),
        owner=fx['owner'],program=fx['temporary'] or face[1]+1,central=face[1]+1,xy=fx['xy'],
        left=fx['left'],right=fx['right'],bpm=unpack_from('<H',face,36)[0]/100,clock=clock[23],
        midi=bool(clock[17]),pulse=clock[15],source_mask=clock[20],queue=(a-b)&0xffffffff)
def assign(get,write,idx,fx):
    if not 0<=idx<14 or not int(idx<8)<=fx<=86:raise ValueError('盘区可用 1–86，按键还可填 0 清空。')
    panel(get(19))
    result=write(0x8000|(idx<<8)|fx)
    if not result:raise RuntimeError('机器拒绝了请求。先松开触摸区和其他按键，只按住左右 Shift 再确认。')
    if result[4+idx]!=fx or get(19)[4+idx]!=fx:raise RuntimeError('回读不一致。请先查看当前分配。')
def show(get):
    p=panel(get(19))
    for i,(name,value) in enumerate(p['slots'].items()):print('%2d  %-10s %s'%(i+1,name,value or '空'))
def path(out,ext):
    out.mkdir(exist_ok=True,parents=True)
    return out/('T54-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid4().hex[:6]+ext)
def watch(get,out,record,follow=False):
    import select
    from contextlib import nullcontext
    target=path(out,'.jsonl') if record else None
    print('按回车停止。每轮轮询面板、时钟、BPM、USB 队列。'+('记录到 '+str(target) if record else '不保存。'))
    with (target.open('x',encoding='utf-8') if target else nullcontext()) as f:
        last=''
        batch=None
        last_dsp=None
        deadline=0
        if follow:print('普通开机联合监视。保持 Live 音频开启。会读取极短的声音片段，只显示状态和峰值，不保存。')
        while True:
            row=status(get)
            if f:print(json.dumps(row,ensure_ascii=False),file=f,flush=True)
            line='{owner}  效果 {program:02d}  中央 {central:02d}  XY {xy}  左盘 {left}  右盘 {right}  BPM {bpm:g}  时钟 {clock}  MIDI {midi}  输入掩码 {source_mask}  队列 {queue}'.format(**row)
            if line!=last:print(row['time'][11:23],line,flush=True)
            last=line
            if follow and monotonic()>=deadline:
                session=get(2)
                if not session or len(session)!=40:raise RuntimeError('USB 已断开')
                sid,phase=unpack_from('<II',session)
                if sid and phase in (3,7):
                    if get(1) is not None:
                        batch={'key':(sid,phase),'until':monotonic()+12,'pages':[]}
                    else:raise RuntimeError('请求快照未获确认')
                else:print('当前只看面板。要看 DSP，请保持 Live 输入选中 KAOSS DJ。')
                deadline=monotonic()+16
            end=monotonic()+0.10
            while True:
                delay=max(0,end-monotonic())
                if select.select([sys.stdin],[],[],min(delay,.003) if batch else delay)[0]:
                    sys.stdin.readline()
                    return
                if batch:
                    packet=get(2)
                    if not packet or len(packet)!=40 or unpack_from('<II',packet)!=batch['key']:
                        print('录放状态改变，已丢弃本次快照。')
                        batch=None
                    elif monotonic()>=batch['until']:
                        print('快照不完整，继续看面板。')
                        batch=None
                    else:
                        if word(packet[16:]):
                            if not batch['pages'] or batch['pages'][-1]!=packet:batch['pages'].append(packet)
                        # Retry assembly only on the final ordinal of each pass.
                        item=word(packet[16:])
                        if item and item[0]==88:
                            try:d=decode(collect(batch['pages']))
                            except RuntimeError:pass
                            else:
                                stamp=(batch['key'],d['generation'])
                                if stamp!=last_dsp:
                                    fx=d['fx']
                                    levels='   '.join(key+' '+('静音' if v is None else str(v)+'dBFS') for key,v in d['levels_dbfs'].items() if key in ('Master_pre','Master_post','to_MCU','Deck_A','Deck_B','headphones'))
                                    print('DSP 快照',d['generation'],'临时效果',fx['temporary'] or '无','中央',fx['central'],'加载次数',fx['loads'],levels,flush=True)
                                    last_dsp=stamp
                                batch=None
                    if not batch:deadline=monotonic()+4
                if monotonic()>=end:break
def save(get,out):
    data=one(get)
    if 'note' in data:print(data['note'])
    if 'dsp' in data:print('DSP 效果状态',data['dsp']['fx'])
    target=path(out,'.json')
    save_new(target,json.dumps(data,ensure_ascii=False,indent=2).encode())
    print('已保存',target)
def selftest():
    from struct import pack
    checked(lambda _:SIGNATURE+pack('<18H',*PAGES[1:]))
    rows=[bytearray(40) for _ in range(35)]
    rows[19][4:12]=bytes([52,34,14,1,75,42,63,48])
    get=lambda k:bytes(rows[k])
    def wr(k):
        rows[19][4+((k>>8)&127)]=k&255
        return get(19)
    assert status(get)['owner']=='空闲' and len(cpu(get)['pages'])==33
    for k in range(14):
        for n in [1,86,52]:assign(get,wr,k,n)
    for k,n in [(14,0),(-1,1),(0,0),(9,87),(8,-1)]:
        try:assign(get,wr,k,n)
        except ValueError:continue
        raise AssertionError
    w=[0]*89
    w[69]=3;w[70]=41;w[74]=0x29404003
    assert decode(w)['fx']['temporary']==42 and decode(w)['fx']['xy']==[64,64]
    print('PASS T5.4 local host controls, pages and decoder, no USB open')
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--self-test',action='store_true')
    ap.add_argument('--output',type=Path,default=Path.cwd()/'诊断报告')
    ap.add_argument('--menu',action='store_true')
    a=ap.parse_args()
    if a.self_test:return selftest()
    with USBConnection() as dev:
        def request(k):return dev._vendor_in(0xe7,k,0x3400,40,'T5.4 USB',report_transient=True)
        def get(k):
            if not 0<=k<35:raise ValueError('未知页面')
            return request(k)
        checked(get);panel(get(19))
        if not a.menu:return save(get,a.output)
        while True:
            cmd=input('\n1 实时查看   2 查看并记日志   3 主控和 DSP 快照   4 查看插槽   5 临时改一个插槽   6 联合监视面板和 DSP   0 退出\n请选择并按回车  ').strip()
            if cmd=='0':return
            try:
                if cmd in ('1','2'):watch(get,a.output,cmd=='2')
                elif cmd=='6':watch(get,a.output,False,True)
                elif cmd=='3':save(get,a.output)
                elif cmd=='4':show(get)
                elif cmd=='5':
                    show(get)
                    i=int(input('插槽序号 1–14  '))-1
                    if not 0<=i<14:raise ValueError('请选择 1–14')
                    n=int(input('效果号 1–86，清空按键填 0  '))
                    if input('将 %s 设为 %d，重启恢复默认。按住机器两边 Shift，按回车确认。输入其他内容取消  '%(SLOTS[i],n)):continue
                    assign(get,request,i,n)
                    print('已回读确认，可以松开 Shift。')
            except (ValueError,RuntimeError) as err:print(err)
if __name__=='__main__':
    try:main()
    except (EOFError,KeyboardInterrupt):pass
    except (RuntimeError,TimeoutError,OSError,ValueError) as err:sys.exit(str(err))
