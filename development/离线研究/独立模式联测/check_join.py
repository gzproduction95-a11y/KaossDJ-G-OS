from stream_join import Join,MASK
from aux_wire import send
from random import Random

def source(n=12):
    r=Random(106)
    records=[]
    for i in range(n):
        seq=(i-3)&MASK
        data=r.randbytes(768)
        ctrl=bytes([0xb6,0x53,i&127])
        records.append((seq,data,ctrl,*send(seq,data,ctrl)))
    return records

def ssi(j,data):
    for i in range(0,len(data),48):j.ssi(data[i:i+48])

def feed(j,row):
    j.uart(row[4])
    ssi(j,row[3])

def check():
    rows=source()
    # Both input cursors initially unknown. The first frame is not necessarily a bank start.
    a=b''.join(r[3] for r in rows[:6])
    w=b''.join(r[4] for r in rows[:6])
    cases=0
    for frame in range(48):
        for octet in range(235):
            j=Join()
            for i in range(6):
                start=octet+i*235
                block=w[start:start+235]
                off=frame*12+i*576
                # Feed a full packet first, then the next audio bank sequence.
                j.uart(block[:91]);j.uart(block[91:])
                ssi(j,a[off:off+576])
            expected=rows[1 if frame==octet==0 else 2:6]
            assert j.out==[(s,d,b'') for s,d,*_ in expected],(frame,octet,[r[0] for r in j.out])
            cases+=1
    print('PASS unknown starts',cases,'= 48 SSI frames x 235 UART bytes, sequence wrap')
    # Complete UART records can arrive up to 96 frames before the SSI record ends,
    # or up to 52 frames afterwards in the 100-frame search window.
    peak=0
    for delta in range(-96,53):
        j=Join()
        events=[(48*(i+1)+delta,1,row[4]) for i,row in enumerate(rows)]
        events.extend((i+1,0,a) for i,a in enumerate([r[3][k:k+12] for r in rows for k in range(0,576,12)]))
        for t,kind,data in sorted(events):
            (j.uart if kind else j.ssi)(data)
        assert j.out==[(s,d,b'') for s,d,*_ in rows[1:]],delta
        peak=max(peak,j.peak)
    print('PASS relative arrival -96..+52 frames, queued complete UART records peak',peak)
    j=Join()
    for row in rows[:3]:feed(j,row)
    assert j.confirm_state(j.epoch)
    ssi(j,rows[3][3]+rows[4][3]+rows[5][3][:60])
    j.uart(rows[3][4])
    assert len(j.out)==2
    print('CONTROL late by 53 frames cannot recover a 48-frame packet in a 100-frame window')
    for i in range(235):
        for mode in ['lost','insert','corrupt']:
            j=Join()
            feed(j,rows[0]);feed(j,rows[1])
            token=j.epoch
            assert j.confirm_state(token)
            feed(j,rows[2])
            assert j.out[-1]==rows[2][:3]
            bad=rows[3][4]
            middle={'lost':b'','insert':b'\0'+bad[i:i+1],'corrupt':bytes([bad[i]^1])}[mode]
            j.uart(bad[:i]+middle+bad[i+1:])
            ssi(j,rows[3][3])
            for row in rows[4:8]:feed(j,row)
            assert j.lock and not j.synced and not j.confirm_state(token)
            # A delimiter inserted at either boundary leaves the original packet intact.
            intact=mode=='insert' and i in (0,234)
            valid={s:d for s,d,*_ in rows[3 if intact else 4:8]}
            assert (rows[3][0] in [x[0] for x in j.out])==intact,(mode,i)
            assert all(valid[s]==d and not c for s,d,c in j.out[2:])
            assert j.out[-1]==(rows[7][0],rows[7][1],b'')
            assert j.confirm_state(j.epoch)
            j.uart(rows[6][4])
            feed(j,rows[8])
            assert j.out[-1]==rows[8][:3]
    print('PASS 705 UART single-byte deletions/insertions/bit flips, stale control gated')
    for cut in range(48):
        for count in (-1,1):
            j=Join()
            feed(j,rows[0]);feed(j,rows[1])
            assert j.confirm_state(j.epoch)
            j.uart(rows[2][4])
            k=cut*12
            d=rows[2][3]
            ssi(j,d[:k]+(d[k:k+12]*2 if count>0 else b'')+d[k+12:])
            for row in rows[3:7]:feed(j,row)
            assert j.lock and not j.synced
            assert j.out[-1]==(rows[6][0],rows[6][1],b'')
            good={s:d for s,d,*_ in rows}
            assert all(good[s]==d for s,d,c in j.out)
    print('PASS 96 missing/duplicated SSI frame cases')
    j=Join()
    for row in rows[:3]:feed(j,row)
    assert j.confirm_state(j.epoch)
    for row in rows[3:7]:ssi(j,row[3])
    assert not j.lock and not j.synced and len(j.out)==2
    for row in rows[7:]:feed(j,row)
    assert j.out[2:]==[(s,d,b'') for s,d,*_ in rows[8:]]
    print('PASS 4 ms UART blackout, no stale control, relock on second valid pair')
if __name__=='__main__':check()
