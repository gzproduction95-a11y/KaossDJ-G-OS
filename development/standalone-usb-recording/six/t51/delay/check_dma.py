"""Read back the stock SPORT/DMA configuration in virtual register memory."""
from struct import unpack_from
from hashlib import sha256
from pathlib import Path
import json
from measure import raw_for,SIM,rt,extract_region
def run(v):
    raw=raw_for(v)
    targets=[(0x26bc,0x258),(0xffa09a6c,0x40)]
    addresses=[(0xffc00800,8),(0xffc00900,8),(0xffc00d00,48),(0xffc00d80,48),
               (0xff800300,48),(0xff800360,48)]
    main=rt.constant(14,rt.STACK-0x40)+rt.call(0x26bc,0xff800000)
    main+=rt.readout(addresses)+rt.halfwords(0x6000,rt.HALT)
    regions=[(f'.sec{a:x}',a,extract_region(raw,2,a,n)) for a,n in targets]
    elf=rt.make_elf([('.entry',rt.ENTRY,main),('.ring',0xff800000,bytes(0x400)),*regions])
    out=rt.run_elf(SIM,rt.OPTIONS,elf,sum(n for a,n in addresses))
    values={};p=0
    for a,n in addresses:
        values[hex(a)]=[hex(x) for x in unpack_from(f'<{n//4}I',out,p)]
        p+=n
    return dict(loaded={hex(a):sha256(b).hexdigest() for _,a,b in regions},registers=values)

if __name__=='__main__':
    results={v:run(v) for v in ['1.06','T4','T5']}
    assert results['1.06']==results['T4']==results['T5']
    registers=results['1.06']['registers']
    for i in range(2):
        assert registers[hex(0xffc00800+0x100*i)]==['0x4400','0x31f']
        dma=registers[hex(0xffc00d00+0x80*i)]
        desc=0xff800300+0x60*i
        buf=0xff8000c0+0x180*i
        assert dma[0]==hex(desc) and dma[2]=='0x7608' and dma[4:6]==['0x10','0x4']
        assert dma[11]==hex(0x4000+0x2000*i)
        banks=registers[hex(desc)]
        for k in range(3):
            j=(k+1)%3
            assert banks[4*k:4*k+4]==list(map(hex,[desc+16*j,buf+64*k,0x107609,buf+64*j]))
    Path(__file__).with_name('dma_config.json').write_text(json.dumps(results,indent=2)+'\n')
    print('PASS identical DMA4 and DMA6 TX sizes, descriptor rings, and SPORT0/1 TX control settings in 1.06, T4 and T5')
