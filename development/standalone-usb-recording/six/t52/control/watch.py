from pathlib import Path
from struct import pack
from side import asm,call,direct_jump
from extract_dsp_region import extract_region
BASE=0xcc9c00
BEGIN=0xe7a06c
IN=0xe7f100
SITE=0xe7a074
STOCK=0xe9e63e
def attach(b):
    code=bytearray(asm(Path(__file__).with_suffix('.S').read_text()))
    for kind,fn in ((1,direct_jump),(2,call),(3,direct_jump)):
        tag=pack('<HH',0xdead,kind)
        assert code.count(tag)==1
        i=code.index(tag)
        code[i:i+4]=fn(BASE+i,IN if kind==1 else STOCK)
    for a,p in b.blocks.items():
        assert a+(p if type(p)==int else len(p))<=BASE or a>=BASE+len(code)
    assert BASE+len(code)<0xccb000 and SITE not in b.patches
    assert extract_region(b.work,2,SITE,4)==call(SITE,STOCK)
    b.blocks[BASE]=bytes(code)
    assert extract_region(b.work,2,BEGIN,4)==direct_jump(BEGIN,IN)
    b.patches[BEGIN]=direct_jump(BEGIN,BASE)
    b.patches[SITE]=call(SITE,BASE+4)
    return b
