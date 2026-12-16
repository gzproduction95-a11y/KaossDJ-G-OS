"""Live status and preserved reply bytes over the existing KDR3/4/5 vendor-IN pages."""
from argparse import ArgumentParser
from collections import Counter
from datetime import datetime
from json import dumps, loads
from pathlib import Path
import sys
from time import monotonic, sleep
from uuid import uuid4
from master_monitor import USBConnection, CODE, INDEX, SIZES, snapshot, diagnosis, save_new

PHASES = {0:'等待校准', 2:'已准备，等切换', 3:'已切换', 7:'已跟随', 10:'关闭中', 26:'核对回传', 32:'恢复本机'}
OUT = Path(__file__).resolve().parents[1]/'固件交付/USB录音监视器'


def ack(data, seed, fill):
    """Validate the retained packet, never count it as a new UART transaction."""
    if fill or not seed or len(data)!=24 or data[-1] not in PHASES or not data[-1]:
        return None
    check=data[-1]
    prefix=bytearray((0xb6,0x72,0x4d))
    for i in range(5):
        part=(seed>>(7*i))&127
        check ^= part
        prefix.extend((0xb6,0x73,part))
    prefix.extend((0xb6,0x74,check,0xb6,0x75,data[-1]))
    return data[-1] if prefix==data else None


def read_one(dev):
    pages=[]
    def get(i):
        data=dev._vendor_in(CODE,i,INDEX,SIZES[i],'读取独立录音状态',report_transient=True)
        pages.append(data)
        return data
    row=snapshot(get)
    packet=pages[1][16:40]
    row.update(reply_hex=packet.hex(),checked_ack=ack(packet,row['seed'],row['reply_fill']))
    return row


def summary(rows):
    last=rows[-1]
    recent=[]
    for row in reversed(rows):
        if (row['opened'],row['profile'])!=(last['opened'],last['profile']):
            break
        recent.append(row)
    recent.reverse()
    code,msg=diagnosis(recent)
    if code=='ready' and recent[-1]['ms']-recent[0]['ms']>=1500 and all(r['phase']==2 for r in recent):
        msg='采样期间持续等待切换。主控仍按程序给 USB 送静音。'
    return dict(code=code,message=msg,opening=last['opened'],samples=len(recent),
                phase_counts=dict(Counter(r['phase'] for r in recent)),
                valid_ack_snapshots=dict(Counter(r['checked_ack'] for r in recent if r.get('checked_ack'))),
                nonzero_slots=sum(any(r['usb_slots']) for r in recent),
                usb_read_positions=sorted({r['usb_read'] for r in recent}),
                usb_write_positions=sorted({r['usb_write'] for r in recent}))


def display(r):
    pair=lambda k:''.join(str(v) for v in r[k])
    stage=PHASES.get(r['phase'],'未知')
    if not r['opened'] or r['internal_alt']!=2:
        stage='录音未打开'
    elif r['stop']:
        stage='正在停止'
    elif r['phase']==0 and r.get('dsp'):
        stage='DSP 状态 '+str(r['dsp']['status'])
    elif r['phase']==0 and not r['seed'] and r['token']:
        stage='启动超时'
    valid=r.get('checked_ack')
    return (f"{r['ms']/1000:6.1f}s  {r['profile']}  第{r['opened']}次   {stage}  "
            f"回复 {valid or '·'}  收 {pair('rx')}  发 {pair('tx')}  USB {pair('usb_slots')}")


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('--seconds',type=int,default=120,choices=range(1,3601),metavar='1..3600')
    p.add_argument('--replay',type=Path)
    args=p.parse_args()
    if args.replay:
        trace=loads(args.replay.read_text())
        print(dumps(summary(trace['rows']),ensure_ascii=False,indent=2))
        return
    rows=[]
    error=None
    stamp=datetime.now().astimezone()
    print('实时只读监视，不录音。按 Ctrl+C 结束并保存。')
    print('收、发和 USB 表示抽查的数据是否非零。1 也可能是底噪或控制标记。')
    try:
        with USBConnection() as dev:
            start=monotonic()
            next_line=0
            last=None
            while monotonic()-start<args.seconds:
                t=monotonic()
                r=read_one(dev)
                r.update(ms=round((t-start)*1000),span_ms=round((monotonic()-t)*1000))
                rows.append(r)
                state=(r['opened'],r['phase'],r['stop'],r['internal_alt'])
                if state!=last or t>=next_line:
                    print(display(r),flush=True)
                    last=state
                    next_line=t+0.5
                sleep(0.11)
    except KeyboardInterrupt:
        print('已停止采集。')
    except (RuntimeError,OSError) as exc:
        error=str(exc)
        print('读取中断。'+error,file=sys.stderr)
    if not rows:
        p.exit(1,'没有有效数据。请确认设备在普通 Standalone 模式，未按 A+B。\n')
    stats=summary(rows)
    result=dict(format='KDJ-watch-1',time=stamp.isoformat(),error=error,summary=stats,rows=rows)
    path=OUT/('观察-'+stamp.strftime('%Y%m%d-%H%M%S')+'-'+uuid4().hex[:6]+'.json')
    save_new(path,dumps(result,ensure_ascii=False,indent=2).encode('utf8'))
    print(stats['message'])
    print('已保存',path)
    if error:
        sys.exit(1)


if __name__=='__main__':
    main()
