"""T1 playback diagnostics. Vendor IN only, no audio interface claim."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from r6_monitor import USBConnection, CODE, INDEX, ssi, marker, Trace, report_dsp, save_new
from struct import unpack_from
from time import monotonic,sleep
from datetime import datetime
import json
def peak(data):
    return max(map(abs,data),default=0)
def pcm(raw):
    return [int.from_bytes(raw[i:i+3],'little',signed=True) for i in range(0,len(raw)-2,3)]
def kind(a):
    if not a:return 'invalid'
    if marker(a,0):return 'gain'
    if all((a[2*i]&3)==i and (a[2*i+1]&3)==3-i for i in range(4)):return 'USB'
    return 'other'
def sample(page):
    magic,prod,cons,prime=unpack_from('<3IB',page(23))
    assert magic==0x44555032
    slots=[pcm(page(n)) for n in (24,25,26)]
    usb=[peak(v for q in slots for v in q[j::4]) for j in range(4)]
    a=ssi(page(16))
    b=ssi(page(18))
    mix=ssi(page(12),receive=True)
    cap=pcm(page(20))
    gains=unpack_from('<hh',page(7,4))
    return [prod,(prod-cons)&0xffffffff,prime,*usb,kind(a),peak(a or []) if kind(a)=='USB' else None,peak(b or []),peak(mix or []),peak(cap),*gains]
def run(duration):
    trace=Trace('KDR9')
    rows=[]
    with USBConnection() as dev:
        def page(i,n=32):
            data=dev._vendor_in(CODE,i,INDEX,n,'T1 只读状态',report_transient=True)
            if not data or len(data)!=n:raise ValueError(i)
            return data
        assert page(0,4)==b'KDR9'
        start=next_poll=monotonic()
        print('sec phase produced queued primed U1 U2 U3 U4 A_mode A_usb B_send Mix Rec gainA gainB')
        while monotonic()-start<duration:
            reply=page(1,60)
            trace.feed(reply)
            if monotonic()>=next_poll:
                row=[round(monotonic()-start,3),unpack_from('<I',reply,4)[0],*sample(page)]
                rows.append(row)
                if len(rows)%6==1:print(*row,flush=True)
                next_poll=monotonic()+.075
            sleep(.004 if not trace.complete else .02)
    dsp=report_dsp(trace)
    path=Path(__file__).resolve().parents[2]/'offline-audit'/('T1-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'.json')
    save_new(path,json.dumps(dict(columns='sec phase produced queued primed U1 U2 U3 U4 A_mode A_usb B_send Mix Rec gainA gainB'.split(),rows=rows,dsp=dsp,dsp_words=trace.words),ensure_ascii=False,indent=1).encode())
    print(path,len(trace.words),dsp and (dsp['state'],dsp['peaks24']))
if __name__=='__main__':run(10)
