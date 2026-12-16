from candidate52 import T51,contextmanager,replace,patch,sha256,pair,isr,watch,Path
from tempo52 import assemble,pack_into,factory_word_sum
import candidate52 as previous,watch53
HOME=Path(__file__).resolve().parent
T52=T51.parent/'DualDeck-T5.2'
OLD=next(T52.glob('*.bin')).read_bytes()
V52=next(T52.glob('*.vsb')).read_bytes()
assert sha256(OLD).hexdigest()=='3be70d00e3fa8bfbf9578ab9fc57d2f4e2d2c544b38405cbb91a0efb49c2f666'
def uart(v):
    s=slice(0xc74e-0x4f00,0xc7a2-0x4f00)
    code=assemble(HOME/'uart.S')[2:86]
    assert v[s]==V52[s] and len(code)==84
    out=bytearray(v);out[s]=code
    pack_into('<H',out,270,0)
    pack_into('<H',out,270,-factory_word_sum(out[256:])&65535)
    return bytes(out)
def attach(b):
    for a,p in b.blocks.items():
        assert a+(p if type(p)==int else len(p))<=0xcc9400 or a>=0xcc9408
    b.blocks[0xcc9400]=8
    return watch53.attach(b)
def source(original):
    def generate(*args,**kwargs):
        s=original(*args,**kwargs)
        assert s.count('JUMP done;')==2 and s.count('\nshadow:\nLINK 12;')==1
        s=s.replace('JUMP done;','JUMP limited;').replace('\nshadow:\nLINK 12;','\nshadow:\nLINK 20;')
        for a,b in ((isr.DATA,isr.SHADOW_DATA),(isr.SHADOW_DATA,isr.DATA)):
            copy=isr.copy_stereo(a+0x918,b+0x908)
            assert s.count(copy)==1
            s=s.replace(copy,copy.replace('[P1]=R0;', '[SP+12]=R0; [SP+16]=R1; R0=R0>>>2; R1=R1>>>2; [P1]=R0;'))
        return s+(HOME/'limit.S').read_text()
    return generate
@contextmanager
def isolated():
    src=previous.controller_source()
    tag='shadow_commit:\n    R0 = R7 >> 24;'
    assert src.count(tag)==1
    src=src.replace(tag,'shadow_commit:\n    ADDR P0, 0xcc9400\n    R0=0; [P0]=R0; [P0+4]=R0;\n    R0 = R7 >> 24;')
    with patch.object(previous,'controller_source',lambda:src), previous.isolated(), patch.object(watch,'attach',attach), patch.object(isr,'dispatch_source',source(isr.dispatch_source)):
        yield
def candidate():
    b,c=previous.candidate()
    v=uart(c.vsb)
    pair.verify(v,c.dsp,OLD)
    assert pair.sectors(c.dsp,OLD)==pair.sectors(c.dsp)
    return b,replace(c,vsb=v)
if __name__=='__main__':
    from capstone import *
    v=uart(V52)
    for i in Cs(CS_ARCH_ARM,CS_MODE_MCLASS|CS_MODE_THUMB).disasm(v[0xc74e-0x4f00:0xc7a2-0x4f00],0xc74e):
        print(hex(i.address),i.mnemonic,i.op_str)
    with isolated():
        b,c=candidate()
        print('build',c.hashes)
