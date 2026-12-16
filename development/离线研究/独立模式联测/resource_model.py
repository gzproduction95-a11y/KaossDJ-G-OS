"""Resolve fixed addresses and event deadlines from saved CPU replay measurements."""
from envlab import HERE, ROOT,SIM
from bandwidth import descriptors,duplex_configuration,usec
from pathlib import Path
from random import Random
import re,ast

def memory():
    stock=(ROOT/'official/KaossDJ_v0106.vsb').read_bytes()[256:]
    eps={d[2]:int.from_bytes(d[4:6],'little') for d in descriptors(duplex_configuration(stock)) if d[1]==5}
    assert eps=={0x83:294,1:294,0x81:3,2:64,0x82:64}
    eps[1]=588
    eps.update({4:196,0x84:3})
    addr=64
    print('FIFO EP0 0..63')
    for ep in [1,0x83,4,2,0x82,0x81,0x84]:
        n=eps[ep]
        size=max(8,1<<(n-1).bit_length())
        assert 1<=ep&127<=7 and addr%8==0 and size<=1024
        print('FIFO',hex(ep),n,size,addr,addr+size-1)
        addr+=size
    assert addr==2000 and addr+256>2048
    bus=sum(usec(eps[ep],bool(ep&128)) for ep in eps if ep&127!=2)
    assert bus<900
    print('Periodic us',round(bus,2),'remaining FIFO',2048-addr,'single buffer only for audio')
    # Verify the current application's scratch boundaries, not a new linker allocation.
    start=0x20002b4c
    assert start+400+708+768+23+149==0x2000334c
    assert 0x2000078c+588*3==0x20000e70
    assert 0x20005800-(0x20004a5c+3440)==52
    for ch in (23,9):
        print('MCU UART1 TX candidate',ch,'primary/alternate',*(hex(0x20002000+16*ch+d) for d in [0,512]))
    text=(HERE/'dma_watch.txt').read_text()
    assert text.count('PASS unused 9/23')==3
    # GDB's port IDs are not accepted as proof of the real chip mapping.
    src=Path(SIM).parent/'gdb-15.2/sim/bfin/dv-bfin_dmac.c'
    if src.exists():
        ports=src.read_text().split('bfin_dmac_52x_ports[] =')[1].split('};')[0]
        print('GDB 15.2 model ports',re.findall(r'"(uart@\d_..)",\s+(\d+)',ports))

def cost():
    base=(HERE/'baseline_cost.txt').read_text().splitlines()
    lookup=lambda k:next(line[len(k):].strip() for line in base if line.startswith(k))
    ssi=list(map(int,lookup('SSI0_2').split()))
    assert len(ssi)==12
    other=int(lookup('OTHER_USB'))+sum(int(lookup(k).split()[-1]) for k in ['SERVICE tap down','SERVICE clock'])
    print('Baseline SSI worst-position sum',sum(ssi),'USB + panel + clock allowances',other)
    trials=(HERE/'triple_bench.txt').read_text().splitlines()
    for lut in (0,4,8):
        pub=list(map(int,next(v for v in trials if v.startswith(f'EACH4 {lut} ')).split()[2:]))
        detail=next(v for v in trials if v.startswith(f'PASS LUT {lut} '))
        peak=max(ast.literal_eval(detail[detail.index('['):detail.index(']')+1]))
        print('LUT',lut,'peak total instruction scenario',sum(ssi)+other+peak,
              'cycles/instruction limit incl old playback',round(80000/(sum(ssi)+other+peak),3))
        # One IRQ for 4 samples every 1/12 ms. The existing 16 frames cover the first four IRQs.
        # Conservative: all non-audio work happens before the first producer step.
        def trial(cpi,early,reserve):
            if max(ssi)*cpi>=80000/12:return 'irq'
            for k in range(1,13):
                left=k*80000/12-(sum(ssi[:k])+other)*cpi-reserve
                need=0 if k<4 else pub[k-4] if early else peak
                if k==12:need=peak
                if need*cpi>left and need:return 'late@'+str(k)
            return 'ok'
        for cpi in [1,1.5,1.75,2]:
            print('CPI',cpi,'whole',trial(cpi,False,0),'progressive',trial(cpi,True,0),
                  'progressive + 8000 extra cycles',trial(cpi,True,8000))
        if lut==4:
            assert trial(1.5,False,0)!='ok' and trial(1.5,True,8000)=='ok'
        if lut==0:assert trial(1.5,True,0)!='ok'
    # Bounded injection delay relative to each 1 ms block. Two vs three TX slots. First audio
    # group sent at 1/3 ms. DSP holds that group until +2 ms; verify both links before reuse.
    decode_ns=round(1e9*14300/516096000)
    for frames in [48,96,100,144]:
        rng=Random(2026)
        finished=late=busy=busy3=0
        margin=10**9; deadline=0; worst=10**9
        for ms in range(60000):
            start=ms*1000000
            ready=start+rng.randint(650000,990000)
            finished=max(finished,ready)+875140+rng.randint(0,80000)+(300000 if ms%107==0 else 0)
            busy+=finished>start+2000000
            busy3+=finished>start+3000000
            slack=start+333333+round(frames*1e9/48000)-max(finished,start+1333333)
            # CPU budget model only. One pessimistic 4-sample wait plus virtual decode cycles.
            after=slack-83334-decode_ns
            worst=min(worst,after)
            deadline+=after<0
            late+=slack<0
            margin=min(margin,slack)
        print('DSP hold frames',frames,'late',late,'double buffer overruns',busy,'triple overruns',busy3,'min slack us',margin/1000,'late incl wait and decode',deadline,'min after us',worst/1000)
        assert (not late)==(frames>=96) and busy==749 and busy3==0
        assert (deadline==0)==(frames>=100)
if __name__=='__main__':memory();cost()
