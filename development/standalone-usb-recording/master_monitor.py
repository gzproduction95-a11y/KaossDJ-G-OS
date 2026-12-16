"""Read KDP8 R3, R4 and R5 Standalone diagnostics without claiming an audio interface."""
from argparse import ArgumentParser
from datetime import datetime
from json import dumps
from pathlib import Path
from struct import unpack, unpack_from
from time import monotonic, sleep
from uuid import uuid4
from read_spi_diagnostic import USBConnection, save_new

SIZES = (12,60,32,16,4,4,4,4,1,4,1,8)
CODE, INDEX = 0xe7, 0x3300


def diagnostic(packet,token,pinned,fill):
    # Only a complete 24-byte response. Bytes in this buffer survive timeouts.
    if fill or not token or len(packet)!=24 or packet[:3]!=bytes.fromhex('b6724d'):
        return None
    if packet[18:20]!=b'\xb6\x74' or packet[21:23]!=b'\xb6\x75':
        return None
    phase=packet[-1]
    if not 64<=phase<=69:
        return None
    check=phase
    value=0
    for n in range(5):
        i=3+3*n
        digit=packet[i+2]
        if packet[i:i+2]!=b'\xb6\x73' or digit>(15 if n==4 else 127):
            return None
        check^=digit
        value|=digit<<(7*n)
    if check!=packet[20]:
        return None
    seed=token-1
    if phase<68:
        if value!=(0 if phase==64 else seed):
            return None
        return dict(status=phase)
    index=value&255
    if index>=130 or value>>24!=(seed&255):
        return None
    return dict(status=phase,seed_low=value>>24,delay=64-index//2,source='R' if index&1 else 'L',
                inverted=bool(value&256),mean_error=min(32767,(value>>9)&32767),
                comparable=(phase==69 or pinned==8192))


def snapshot(get, *, r6=False):
    profiles = (b'KDR6',b'KDR7',b'KDR8',b'KDR9') if r6 else (b'KDR3',b'KDR4',b'KDR5')
    pages=[]
    for n,size in enumerate(SIZES):
        data=get(n)
        if not data or len(data)!=size:
            raise RuntimeError(f'第 {n} 项状态未返回。请确认已刷 R3、R4 或 R5，拨在 Standalone，正常开机且没按 A+B。')
        if n==0 and (data[:4] not in profiles or max(data[4:11])>1 or data[11]):
            raise RuntimeError('未识别到 R3、R4 或 R5 状态签名，已停止。')
        pages.append(data)
    signal,session,loader,usb,callback,pcm,uart,gain,alt,tick,mode,queue=pages
    seed,phase,fill,prefix=unpack_from('<4I',session)
    pinned,token,wait,stop,dry=unpack_from('<5I',session,40)
    retries,ready,frame,frame_tick,tx_tick,frame_state,claimed,opened=unpack('<8I',loader)
    detail=None
    if signal[:4] in (b'KDR4',b'KDR5',b'KDR6',b'KDR7',b'KDR8',b'KDR9') and phase==0 and not stop:
        detail=diagnostic(session[16:40],token,pinned,fill)
    return dict(profile=signal[:4].decode(),dsp=detail,loaded=ready,mode=mode[0],internal_alt=alt[0],board=usb[0],
                callback=hex(unpack('<I',callback)[0]),capture=pcm[1],reinit=pcm[2],
                usb_read=unpack_from('<H',usb,8)[0],usb_write=unpack_from('<H',usb,12)[0],
                queue=list(queue[:4]),uart_cursors=list(unpack('<HH',uart)),gains=list(unpack('<hh',gain)),
                frame=frame,frame_state=frame_state,tick=unpack('<I',tick)[0],frame_tick=frame_tick,
                last_tx_tick=tx_tick,opened=opened,claimed=claimed,seed=seed,phase=phase,
                remaining=retries,reply_fill=fill,reply_prefix=hex(prefix),
                reply_header=session[16:19]==bytes.fromhex('b6724d'),
                reply_phase=session[39] if session[37:39]==bytes.fromhex('b675') else None,
                gain_hold=pinned,token=token,wait=wait,stop=stop,dry_wait=dry,
                rx=list(signal[4:6]),tx=list(signal[6:8]),usb_slots=list(signal[8:11]))


def diagnosis(rows):
    r=rows[-1]
    if r['mode']!=0:
        return 'mode','主控当前没有按独立混音模式运行。'
    if r['loaded']!=1:
        return 'loader','开机时主控没有确认录音模块加载成功。先查启动读取和校验。'
    if r['internal_alt']!=2 or not r['opened']:
        return 'closed','最后一次采样时未见 48 kHz 录音流打开。'
    if not r['board'] or not r['capture'] or r['callback']!='0xe9dd':
        return 'audio','录音流已打开，但音频板就绪、录音开关或回调有一项不符。'
    if r['stop'] and r['claimed']!=r['opened']:
        return 'stopping','新的录音请求已打开，仍在等待上一轮录音停止。'
    if r['frame_state']!=2 or r['claimed']!=r['opened']:
        return 'start','主控没有接手本次录音请求。需检查 USB 帧进度和启动条件。'
    if r['stop'] or r['phase'] in (10,26,32):
        return 'stopping','主控正在退出录音，需检查是否误判了 USB 断开。'
    if not r['phase']:
        if not r['seed'] and not r['remaining'] and r['token']:
            if r.get('profile') in ('KDR4','KDR5','KDR6','KDR7','KDR8','KDR9'):
                detail=r.get('dsp')
                if not detail:
                    return 'no_report','未拿到本轮有效的 DSP 报告。暂时无法区分命令没到和回复没回来。'
                if sum(x.get('dsp')==detail and x['opened']==r['opened'] and x['token']==r['token'] for x in rows)<2:
                    return 'unstable','只有一份匹配的状态，暂时无法确认。'
                status=detail['status']
                explanations={64:'收到轮询回复，但没有可核对的启动编号。',65:'DSP 收到了启动请求，尚未分配到校准缓冲区。',
                              66:'DSP 已接手启动，但上次报告时采样还没完成。',67:'DSP 完成了校准计算，但没能建立回录需要的历史缓冲。'}
                if status in explanations:
                    return f'dsp_{status}',explanations[status]
                mode='音乐' if status==68 else '内部测试信号'
                desc=f'DSP 收到了请求，{mode}校准未通过。'
                if status==68 and detail['comparable'] and detail['mean_error']<32767:
                    lane='左' if detail['source']=='L' else '右'
                    sign='反相' if detail['inverted'] else '同相'
                    desc+=f"短片段最接近{lane}声道{sign}，延迟 {detail['delay']} 帧，平均误差 {detail['mean_error']}。仅供定位。"
                return f'dsp_{status}',desc
            return 'timeout','主控已发起录音，重试结束仍未接受 DSP 确认。此时设计上会送静音。'
        return 'waiting','还没有看到主控接受 DSP 的确认。'
    if r['phase']==2:
        return 'ready','DSP 已答复准备好，还没确认切换到混音。'
    if r['phase'] not in (3,7):
        return 'unknown','状态值超出已知范围，需复核原始报告。'
    if r['wait']:
        return 'delay','已确认切换，主控仍在等待音频缓冲更新。'
    stable=[x for x in rows if x['opened']==r['opened'] and x['phase'] in (3,7)
            and not x['wait'] and not x['stop'] and x['seed']==r['seed']]
    if len(stable)<3:
        return 'transition','刚观察到切换确认，稳定样本不足。'
    if len({x['token'] for x in stable})==1:
        return 'paused','已收到切换确认，但采样期间音频处理计数没有前进。'
    if not any(any(x['usb_slots']) for x in stable):
        return 'empty','已确认切换，抽查的 USB 录音缓冲区片段都是零。'
    return 'data','录音缓冲区出现了非零数据，还要对照传输进度和 Live。仅凭非零不能确认是完整混音。'


def collect(get,seconds=6,clock=monotonic,pause=sleep):
    rows=[]
    start=clock()
    error=None
    try:
        while clock()-start<seconds:
            t=clock()
            row=snapshot(get)
            row.update(ms=round((t-start)*1000),span_ms=round((clock()-t)*1000))
            rows.append(row)
            pause(0.107)
    except (KeyboardInterrupt,OSError,RuntimeError) as exc:
        if not rows:
            raise
        error=str(exc) or '已停止'
    code,message=diagnosis(rows)
    return dict(format=rows[-1]['profile']+'-1',time=datetime.now().astimezone().isoformat(),complete=error is None,
                error=error,code=code,message=message,rows=rows)


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    directory=parser.parse_args().directory.resolve(strict=True)
    try:
        print('请让音乐继续播放，保持 Live 选中 KAOSS DJ。正在只读检查约 6 秒，不录音。',flush=True)
        with USBConnection() as device:
            def get(n):
                return device._vendor_in(CODE,n,INDEX,SIZES[n],'读取独立录音状态',report_transient=True)
            report=collect(get)
        name=directory/f"{report['format'][2:4]}-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:6]}.json"
        save_new(name,dumps(report,ensure_ascii=False,indent=2).encode('utf8'))
        if not report['complete']:
            print('读取中断，以下只反映中断前的状态。',report['error'])
        print(report['message'])
        print('已保存',name)
        print('请把上面的结论发给我。无需再刷机。')
    except (OSError,RuntimeError,ValueError,KeyboardInterrupt) as exc:
        parser.exit(1,f'读取未完成。{exc}\n请保留提示，先不要重刷。\n')


if __name__=='__main__':
    main()
