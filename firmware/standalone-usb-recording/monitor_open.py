"""Observe the next R3 recording-open handshake. Vendor IN only, no audio."""
import argparse
from datetime import datetime
import json
from pathlib import Path
from struct import unpack,unpack_from
from time import monotonic,sleep
from uuid import uuid4
from master_monitor import CODE,INDEX,SIZES,USBConnection,save_new,snapshot,diagnosis

DEST=Path(__file__).resolve().parents[1]/'固件交付/KDP8-R3'


def capture(get,timeout=150,clock=monotonic,pause=sleep):
    baseline=snapshot(get)
    if baseline['loaded']!=1 or baseline['mode']!=0:
        raise RuntimeError('当前未加载独立录音模块。')
    print('等待 Live 重新打开输入。当前打开次数',baseline['opened'],flush=True)
    start=clock()
    def page(n):
        data=get(n)
        if not data or len(data)!=SIZES[n]:
            raise RuntimeError(f'状态页 {n} 不完整。')
        return data
    while clock()-start < timeout:
        state=page(2)
        if unpack_from('<I',state,28)[0]!=baseline['opened']:
            break
        pause(0.009)
    else:
        raise TimeoutError('未观察到新打开。没有改动声卡。')
    begin=clock()
    rows=[]
    result=dict(format='KDR3-open-1',time=datetime.now().astimezone().isoformat(),baseline=baseline,rows=rows,tail=[])
    try:
        while clock()-begin<0.36:
            t=clock()
            msg=page(1)
            state=page(2)
            uart=page(6)
            retries,ready,frame,frame_tick,tx_tick,frame_state,claimed,opened=unpack('<8I',state)
            seed,phase,fill,prefix=unpack_from('<4I',msg)
            row=dict(ms=round(1000*(t-begin),2),seed=seed,phase=phase,fill=fill,prefix=hex(prefix),
                     header=msg[16:19]==b'\xb6\x72\x4d',
                     reply=msg[39] if msg[37:39]==b'\xb6\x75' else None,
                     gain=unpack_from('<h',msg,40)[0],token=unpack_from('<I',msg,44)[0],
                     retries=retries,frame=frame,frame_tick=frame_tick,tx_tick=tx_tick,
                     claimed=claimed,opened=opened,uart=list(unpack('<HH',uart)))
            rows.append(row)
            pause(.0007 if row['ms']<160 else .008)
        for i in range(14):
            result['tail'].append(snapshot(get))
            pause(.069)
        result['code'],result['message']=diagnosis(result['tail'])
    except (KeyboardInterrupt,OSError,RuntimeError) as exc:
        result['error']=str(exc) or '已中断'
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds',type=int,choices=range(5,301),default=150,metavar='5..300')
    args=parser.parse_args()
    try:
        with USBConnection() as dev:
            def get(n):
                return dev._vendor_in(CODE,n,INDEX,SIZES[n],'只读录音启动状态',report_transient=True)
            report=capture(get,timeout=args.seconds)
        path=DEST/f'Open-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:6]}.json'
        save_new(path,json.dumps(report,ensure_ascii=False,indent=2).encode())
        print(report.get('message',report.get('error')),path,flush=True)
    except (OSError,RuntimeError,KeyboardInterrupt) as exc:
        parser.exit(1,f'{exc}\n')
