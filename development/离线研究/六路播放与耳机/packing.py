"""Test a bit layout in Python and two emulated MCU DMA banks. No USB or device I/O."""
from pathlib import Path
from struct import pack
from random import Random
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'standalone-usb-recording'))
from check_ssi_tx_tag import (STOCK, VSB_SHA, sha256, dma_fixture, DMA_BANKS, OUTPUT,
                              STATE, decode, call, ISR, read)

def layout(frame):
    # Stereo headphone L on the low bytes of pair A, R on the low bytes of B.
    return tuple(((x & 65535)<<8) | ((frame[4+i//2] >> (8*(1-i%2)))&255)
                 for i,x in enumerate(frame[:4]))

def signed(x):return (x^32768)-32768

def recover(words):
    return tuple(signed(w>>8) for w in words)+tuple(
        signed(((words[i]&255)<<8)|(words[i+1]&255)) for i in (0,2))

def verify():
    stock=STOCK.read_bytes()
    assert sha256(stock).hexdigest()==VSB_SHA
    cpu,completed,_=dma_fixture(stock[256:],None)
    rng=Random(72)
    frames=[tuple(signed(1<<b if i==ch else 0) for i in range(6))
            for ch in range(6) for b in range(16)]
    frames+=[(x,)*6 for x in (0,-32768,32767,-1)]
    frames+=[tuple(rng.randrange(-32768,32768) for _ in range(6)) for _ in range(4096)]
    for offset in range(0,len(frames),4):
        block=frames[offset:offset+4]
        channel,_,_,tx0,tx2=DMA_BANKS[(offset//4)%2]
        completed.clear()
        completed.add(channel)
        cpu.mem_write(OUTPUT,pack('<16I',*(w<<8 for f in block for w in layout(f))))
        call(cpu,ISR)
        a,b=[decode(read(cpu,STATE+reg,32)) for reg in [tx0,tx2]]
        for k in range(4):
            j=k*2
            words=tuple(x>>4 for x in a[j:j+2]+b[j:j+2])
            assert recover(words)==block[k]
    print('PASS: 96 one-bit vectors, 4 limits, 4096 random frames; stock MCU 0x8538 TX packing + Python unpack')
    print('Not tested: board transfer, DSP unpacker, controls, live timing, USB enumeration.')
if __name__=='__main__':verify()
