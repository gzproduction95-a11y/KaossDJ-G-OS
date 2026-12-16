"""Offline mapping of native Standalone input slots to crossfader and Master."""
import argparse
from pathlib import Path
from struct import pack_into, iter_unpack
from tempfile import TemporaryDirectory
from hashlib import sha256

from check_dsp_master_runtime import DUMP, DUMP_SHA, source, fixture, OPTIONS, run_elf, assemble, call
from check_master_hardware_replay import read_record

ROOT = Path(__file__).resolve().parent.parent
ADC = ROOT / '固件交付/通用诊断-一次安装测试/Master-47c42e0b-a398-447e-a73b-2dfb33f89481.json'


def measure(sim, asm):
    stock = DUMP.read_bytes()
    assert sha256(stock).hexdigest() == DUMP_SHA
    image, ext = source(stock)
    rows, _ = read_record(ADC)
    n = 48
    for slot in [0, 1, 2, 3]:
        data = bytearray(n*128)
        for i, row in enumerate(rows[:4*n]):
            base = i//4*128 + i%4*16 + (slot//2)*64 + slot%2*4
            pack_into('<i4xi',data,base,*row[2:4])
        elf = fixture(image, ext, None, asm, data, 0, n, 0, False, configured=False, blocks=n)
        anchor = call(0xe9d3b0,64)
        assert elf.count(anchor) == 1
        for position in (0,64,127):
            current = elf.replace(anchor,call(0xe9d3b0,position))
            out = run_elf(sim, OPTIONS, current, n*192)
            result = list(iter_unpack('<48i',out))
            peaks=tuple(max(abs(v) for block in result[8:] for v in block[s]) for s in
                                [slice(0,8),slice(8,16),slice(16,32,2),slice(32,48,2)])
            active = (slot==0 and position!=127) or (slot==2 and position!=0)
            assert tuple(map(bool,peaks))==(active,active,slot==1,slot==3)
            print('slot',slot,'crossfader',position,'peaks',peaks)


def fader(sim, asm):
    stock = DUMP.read_bytes()
    assert sha256(stock).hexdigest() == DUMP_SHA
    image, ext = source(stock)
    rows, _ = read_record(ADC)
    from check_r4_panel import packets
    controls={(key,value):packet for key,value,packet,_ in packets()}
    n = 144
    for slot in (0,2):
        data = bytearray(n*128)
        for i, row in enumerate(rows[:4*n]):
            base = i//4*128 + i%4*16 + (slot//2)*64
            pack_into('<i4xi',data,base,*row[2:4])
        for cc in [0x18,0x1a,0x1b,0x1c,0x1d]:
            for channel in (0xb7,0xb8):
                key=(0x21 if channel==0xb7 else 0x50)+cc-0x18
                results=[]
                for value in (0,127):
                    packet=controls[key,value]
                    assert packet==bytes((channel,cc,value))
                    seq = [(0,b,0,0) for b in packet]
                    elf = fixture(image,ext,None,asm,data,0,n,0,False,configured=False,blocks=n,
                                  installed=True,gate_commands=seq,serial_bytes=True)
                    out = run_elf(sim,OPTIONS,elf,n*192+400)
                    result = list(iter_unpack('<48i',out[:n*192]))
                    results.append(tuple(b[:16] for b in result))
                own=(slot==0)==(channel==0xb7)
                assert (results[0]!=results[1])==own,(slot,cc,channel)
                if own and cc==0x18:
                    assert not any(map(any,results[0])) and any(map(any,results[1]))
        print('SPORT',slot//2,'both faders, trim and all three EQ bands passed')


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    for arg in ('sim','assembler','objcopy'):
        parser.add_argument('--'+arg,required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        measure(args.sim,lambda s:assemble(s,args.assembler,args.objcopy,Path(tmp)))
        fader(args.sim,lambda s:assemble(s,args.assembler,args.objcopy,Path(tmp)))
