"""Run the original Blackfin heap init and allocation functions against a linked BIN."""
from .layout import LOW, HIGH, HEAP, extract_region, link, OLD
from check_dsp_background_layout import source, OPTIONS
from check_dsp_mix import ENTRY, HALT, call, constant, halfwords, make_elf, readout, run_elf
from struct import unpack_from
from hashlib import sha256
from envlab import SIM

def heap(image,sim=SIM):
    regions,extra=source(image)
    regions={a:b for a,b in regions.items() if not 0xAD3A60<=a<0xB27150}
    regions.update(extra)
    length=unpack_from('<I',extract_region(image,2,HEAP,4))[0]
    assert 0xe00000+length+1==LOW
    print('BIN',sha256(image).hexdigest(),'heap 3 end exclusive',hex(LOW))
    checks=0x4a0000
    guard=bytes((x*37+97)&255 for x in range(0xe80000-LOW))
    for sizes in ((18448,0x10000,0x60000,0x8000,0x1000,0x100,0x20,0x10,0x2800)+(8,)*12,
                  (0x77f80,0x100,32,16,8,8,8,8,8,8),
                  (0x78000,0x77fc0,8,8,8,8)):
        program=bytearray(constant(14,0x60000)+call(0xEA0858))
        for i,n in enumerate(sizes):
            program+=constant(1,n)+call(0xEA0FB0,3)
            program+=constant(8,checks+4*i)+halfwords(0x9300)
        program+=readout(((checks,4*len(sizes)),(LOW,len(guard))))
        program+=halfwords(0x6000,HALT)
        assert ENTRY+len(program)<0x50000
        elf=make_elf([('.main',ENTRY,program),('.reports',checks,bytes(len(sizes)*4)),
                     ('.guard',LOW,guard)]+[(f'.factory{a:x}',a,v) for a,v in regions.items()])
        result=run_elf(sim,OPTIONS,elf,len(sizes)*4+len(guard))
        assert result[len(sizes)*4:]==guard
        allocations=unpack_from(f'<{len(sizes)}I',result)
        assert 0xe00028 in allocations and 0 in allocations
        assert all(a==0 or 0xe00000<=a<a+n<=LOW for a,n in zip(allocations,sizes))
        print('PASS native heap, bytewise upper guard intact, allocations',tuple(map(hex,allocations)))

if __name__=='__main__':
    from pathlib import Path
    import sys
    heap(Path(sys.argv[1]).read_bytes() if len(sys.argv)>1 else link(OLD,{LOW:b'\x01\x02\x03\x04'}))
