from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from tempfile import TemporaryDirectory
from hashlib import sha256
from struct import pack_into
from t5.storage import arm
import build54 as base
from build55 import T54,PRIOR,V54
HOME=Path(__file__).resolve().parent
T55=T54.parent/'DualDeck-T5.5-Control-2.1'
BIN55=next(T55.glob('*.bin')).read_bytes()
V55=next(T55.glob('*.vsb')).read_bytes()
assert sha256(BIN55).hexdigest()=='bf480eeb3bef4ff36030cde45e18e42a65921da129774cc8e31f7953d0665cd9'
assert sha256(V55).hexdigest()=='b99bbacdbce159edaa02d97db2255601f223f5d91f238e8f2a28645654cf5f27'
old_boot=base.boot
old_link=arm.link
assemble=base.assemble
old_loader=arm.loader
def boot56(v,event):
    def assemble56(path,*args,**kwargs):
        return assemble(HOME/'pages.S' if path==base.HOME/'pages.S' else path,*args,**kwargs)
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        (root/'guard.S').write_bytes((base.HOME/'guard.S').read_bytes())
        text=(base.HOME/'panel.c').read_text()
        assert text.count('poll_assignment();return;')==1
        (root/'panel.c').write_text(text.replace('poll_assignment();return;', 'poll_assignment();if(U32(0x20004a40)==1)((void (*)(void))0x20005a81)();return;'))
        with patch.object(base.link,'HERE',root),patch.object(base,'assemble',assemble56):
            vsb,body=old_boot(v,event)
    data=bytearray(body)
    assert data[1630]==0
    data[1630]=0x56
    return vsb,bytes(data)
def link56(vsb,stage,overlay):
    extra=assemble(HOME/'save.S')
    assert arm.STAGE_END==0x20005a58 and len(extra)%4==0 and len(extra)<=680
    init=arm.STAGE_END+extra.index(b'INI6')+4
    assert init<=0x20005bc0
    def extended(start,addr,data):
        if start==base.spi.ARM_OVERLAY_START:data+=extra
        return old_loader(start,addr,data)
    with patch.object(arm,'loader',extended):
        image,combined=old_link(vsb,stage,overlay)
    app=bytearray(image)
    select=assemble(HOME/'load.S',(f'INIT_ADDR={init+1:#x}',))
    assert len(select)==48
    off=0xe0fc-0x4f00
    assert app[off:off+48]==V55[off:off+48]
    app[off:off+48]=select
    pack_into('<H',app,270,0)
    pack_into('<H',app,270,-base.factory_word_sum(app[256:])&65535)
    print('cold end',hex(arm.STAGE_END+len(extra)), 'resident end',hex(init))
    return bytes(app),combined+extra
@contextmanager
def use56():
    with patch.object(base,'boot',boot56),patch.object(arm,'link',link56):
        yield
def verify(c):
    a=base.spi.ARM_OVERLAY_START
    assert len(BIN55)==len(c.dsp) and len(V55)==len(c.vsb)
    dif=[i for i,(x,y) in enumerate(zip(BIN55,c.dsp)) if x!=y]
    vs=[i+0x4f00 for i,(x,y) in enumerate(zip(V55,c.vsb)) if x!=y]
    print('changed sectors',list(map(hex,sorted(base.pair.service.differences(BIN55,c.dsp)))),'diff',len(dif))
    print('VSB delta',len(vs),list(map(hex,vs)))
    assert all(a<=i<a+1664 or a+5864<=i<a+6544 or i in (0x7fffe,0x7ffff) for i in dif)
    assert c.dsp[a+1630]==0x56 and c.vsb[256:270]==V55[256:270]
    assert not base.factory_word_sum(c.dsp)
    for prior in (BIN55,PRIOR,base.OLD):base.pair.verify(c.vsb,c.dsp,prior)
    print('PASS unchanged DSP, changes confined to ARM overlay and checksum in BIN')
if __name__=='__main__':
    with base.isolated():
        b,c=base.candidate()
        print(c.hashes)
        verify(c)
