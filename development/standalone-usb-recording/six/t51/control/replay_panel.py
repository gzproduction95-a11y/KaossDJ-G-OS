"""Feed archived KTP1 readings to T5 then to the candidate. No hardware."""
import json
from candidate51 import T5,isolated,candidate
from raw_panel import inherited,PanelDesk,report,A_KEYS,B_KEYS,mask,m,STATE
from verify import target
from hashlib import sha256
def read():
    log=next((T5.parent/'触摸面板诊断').glob('*.jsonl'))
    rows=[]
    for ln in log.read_text().splitlines():
        obj=json.loads(ln)
        if obj['type']!='sample':continue
        assert obj['i2c_status']==0 and obj['checksum_ok']
        raw=bytes(obj['raw'][:8])
        assert sum(raw[:4])%256==raw[4] and sum(raw[5:7])%256==raw[7]
        rows.append(raw)
    assert len(rows)==2211
    print(log.name,len(rows),sha256(log.read_bytes()).hexdigest())
    return rows
def replay(c,rows):
    print('ARM plus DSP payload hashes',*c.hashes[:2])
    result=[]
    with inherited(c):
        for count in (4,6):
            d=PanelDesk(count)
            idle=rows[0]
            def submit(raw,k=0):
                pressed=k|int.from_bytes(raw[5:7],'big')<<16
                report(d,pressed,raw[2:4],raw[0:2])
            submit(idle)
            d.clear()
            for tab in (A_KEYS,B_KEYS):
                for name in ('Play','Cue','Sync'):
                    submit(idle,mask(tab,name))
                    submit(idle)
                    assert not d.wire
            for tick,r in enumerate(rows):
                d.time(100*tick)
                submit(r)
                # Model a normal host servicing USB MIDI on every sample.
                d.run(0xb2e8)
                d.run(0xdaa6)
                if d.p.registers[0x122]&1:
                    d.p.registers[0x122]=0
                    d.c.mem_write(0x200018bf,bytes(1))
                    d.run(0xaf92)
            submit(idle)
            s=m.read(d.c,STATE,48)
            assert not any(s[:3]+s[18:24]+s[25:28:2]+s[31:36:4]),s.hex()
            wire=bytes(d.wire)
            for i in (2,3):
                assert 0<wire.count(bytes((182,120,i)))==wire.count(bytes((182,120,i+16)))
            result.append(wire)
            print('PASS archived wheel replay, outputs',count,'UART bytes',len(wire),'idle plus synthetic keys silent, stack',d.finish())
    return result
if __name__=='__main__':
    rows=read()
    ref=replay(target()[1],rows)
    with isolated():
        cur=replay(candidate()[1],rows)
        assert all(i==ref[0] for i in ref+cur)
        print('PASS baseline and candidate match. KTP1 has no transport presses. Serial trace SHA256',sha256(ref[0]).hexdigest())
