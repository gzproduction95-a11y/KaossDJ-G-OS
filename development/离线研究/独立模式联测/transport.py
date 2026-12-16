"""Desktop stress model of split streams, plus exact-width constraints. No USB device."""
import json, re
from struct import unpack_from,pack
from random import Random
from collections import deque
from envlab import ROOT,HERE
from bandwidth import usec
from source_vectors import pack6

def audit():
    app=(ROOT/'official/KaossDJ_v0106.vsb').read_bytes()[256:]
    elf=(ROOT/'KAOSS-DJ-1.06-只读分析.elf').read_bytes()
    assert app in elf
    batches=json.loads((HERE/'rea.json').read_text())
    import hashlib
    for batch in batches:assert batch['sha256']==hashlib.sha256(elf).hexdigest()
    fns={x['requested']:x['pseudocode'] for b in batches for x in b['items'] if x['matched']}
    assert '0x40008008' in fns['0x81b8'] and '0x4000a008' in fns['0x81b8']
    assert '20001ba4' in fns['0x9fc6'] and 'fc99' in fns['0x9f32']
    assert 'FUN_0000c7a2' in fns['0x6c7a']
    for address,value in [(0x8538,'cd49f8b5'),(0x5b10,'7cb5'),(0x5d20,'7cb5'),(0x6ca8,'f0b5adf1')]:
        start=address-0x5000
        print('Direct opcode check',hex(address),app[start:start+4].hex())
        if value:assert app[start:start+4].hex().startswith(value)
    print('REA exact entries',len(fns))
    for key,bit,expected in [('Mode',8,0x1b),('Tap',29,0x17),('A',4,0x2b),('B',25,0x5a),('A-FX',6,0x3d),('B-FX',31,0x6c)]:
        assert app[0xfc9a-0x5000+bit]==expected
    for k,a in [(6,0x6ca8),(0x2b,0x5b10),(0x5a,0x5b10),(0x3d,0x5d20),(0x6c,0x5d20),(0x17,0x710c)]:
        fn=app[0x9730+4*k+2]
        assert unpack_from('<I',app,0x9474+fn*4)[0]==a+1
    observations=[]
    for name in ['KDP8-R6','KDP8-R9']:
        for path in (ROOT/'固件交付'/name).glob('探针-*.json'):
            d=json.loads(path.read_text())
            if d.get('dsp_complete'):
                w=d['dsp_words']
                observations.extend((w[str(i)]&255,w[str(i+2)]&255) for i in range(1,33,4))
    assert len(observations)>=24
    print('Captured MCU-return low bytes L/R:',len(observations),'pairs',sorted(set(observations)))

def stream(trial_ms=60000):
    # Two independent output endpoints sharing a modeled 48 kHz clock. Simulated
    # packet jitter is bounded, not measured. Loss is outside this model.
    queues=[deque(),deque()]
    maximum=[0,0]
    for ms in range(trial_ms):
        for j,unit in enumerate((12,4)):
            n=48+((1,0,-1) if not j else (-1,1,0))[ms%3]
            start=max(ms-1,0)*48+len(queues[j])
            if j==0:
                packet=b''.join(((i*1379+k*0x3a6291)&0xffffff).to_bytes(3,'little')
                                 for i in range(start,start+n) for k in range(4))
            else:
                packet=b''.join(pack('<HH',i&65535,(i^0xbcd1)&65535) for i in range(start,start+n))
            assert len(packet)<=49*unit
            queues[j].extend(packet[i:i+unit] for i in range(0,len(packet),unit))
            maximum[j]=max(maximum[j],len(queues[j]))
            assert len(queues[j])<=120
        if not ms:continue
        for i in range((ms-1)*48,ms*48):
            deck,phones=(q.popleft() for q in queues)
            assert int.from_bytes(deck[:3],'little')==(1379*i)&0xffffff
            assert unpack_from('<HH',phones)==(i&65535,(i^0xbcd1)&65535)
    print('Independent 47/48/49-frame packet schedules:',trial_ms,'ms; peak queued',maximum)
    assert 120*16<=2048

def budget():
    mixed=usec(588,False)+usec(196,False)+usec(294,True)+2*usec(3,True)
    full=usec(882,False)+usec(294,True)+usec(3,True)
    assert mixed<900<full
    print('USB mixed with two feedback endpoints / uniform 24-bit (us):',round(mixed,2),round(full,2))
    for bits in [96,112]:
        deficit=(128-bits)*48000//8
        assert deficit>31250//10
        print('Uncompressed internal shortfall for',bits,'bits/frame:',deficit,'bytes/s')
    # Decoded signal fields for the single USB-deck case. This is only
    # a capacity check, not native protocol compatibility or hardware use.
    rng=Random(947)
    for _ in range(4096):
        stereo=[rng.getrandbits(24) for _ in range(2)]
        hp=[rng.getrandbits(16) for _ in range(2)]
        gain=rng.getrandbits(16)
        packet=b''.join(x.to_bytes(3,'little') for x in stereo)+pack('<HHH',*hp,gain)
        assert len(packet)==12
        assert [int.from_bytes(packet[i:i+3],'little') for i in (0,3)]==stereo
        assert unpack_from('<HHH',packet,6)==(*hp,gain)
    print('One USB deck + HP + other gain: 4096 bit-layout cases only')
if __name__=='__main__':audit();budget();stream()
