from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from tempfile import TemporaryDirectory
from hashlib import sha256
from struct import pack_into
from t5.storage import arm
import build54 as base
import history
from t5.engine import isr
from build55 import T54,PRIOR,V54
HOME=Path(__file__).resolve().parent
T55=T54.parent/'DualDeck-T5.5-Control-2.1'
BIN55=next(T55.glob('*.bin')).read_bytes()
V55=next(T55.glob('*.vsb')).read_bytes()
assert sha256(BIN55).hexdigest()=='bf480eeb3bef4ff36030cde45e18e42a65921da129774cc8e31f7953d0665cd9'
assert sha256(V55).hexdigest()=='b99bbacdbce159edaa02d97db2255601f223f5d91f238e8f2a28645654cf5f27'
T56=T54.parent/'DualDeck-T5.6-Control-2.2'
BIN56=next(T56.glob('*.bin')).read_bytes()
V56=next(T56.glob('*.vsb')).read_bytes()
assert sha256(BIN56).hexdigest()=='0312632b27f84c8375805258b844240203ac810097764ac6ecb82cde0dbcc417'
assert sha256(V56).hexdigest()=='dcb8b2b36a5d4cb3d35e8a3251e9061f670253f3f819f4ba41dd16d921e2537c'
T57=T54.parent/'DualDeck-T5.7-kantrol-2.3'
BIN57=next(T57.glob('*.bin')).read_bytes()
V57=next(T57.glob('*.vsb')).read_bytes()
assert sha256(BIN57).hexdigest()=='58f8b0bbf5a05d21a6c96d55c13913509c2a51c60e22bc4c7a86584a00d211d8'
old_boot=base.boot
old_link=arm.link
assemble=base.assemble
old_loader=arm.loader
def boot58(v,event):
    def assemble58(path,*args,**kwargs):
        return assemble(HOME/'pages.S' if path==base.HOME/'pages.S' else path,*args,**kwargs)
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        (root/'guard.S').write_bytes((base.HOME/'guard.S').read_bytes())
        text=(base.HOME/'panel.c').read_text()
        assert text.count('poll_assignment();return;')==1
        (root/'panel.c').write_text(text.replace('poll_assignment();return;', 'poll_assignment();if(U32(0x20004a40)==1)((void (*)(void))0x20005a81)();return;'))
        with patch.object(base.link,'HERE',root),patch.object(base,'assemble',assemble58):
            vsb,body=old_boot(v,event)
    data=bytearray(body)
    assert data[1630]==0
    data[1630:1652]=bytes(22)
    data[1632]=0x58
    data[1646]=data[1650]=64
    return vsb,bytes(data)
def link58(vsb,stage,overlay):
    extra=assemble(HOME/'save.S')
    assert arm.STAGE_END==0x20005a58 and len(extra)%4==0 and len(extra)<=792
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
def dispatch():
    # Route only the four existing Standalone effect call sites. When the
    # worker is rewriting the graph, forward the original full-level dry pair.
    source=f""".text
LINK 12;
{isr.load('P0',0xcc910e)}
R2=B[P0] (Z);
CC=R2==0; IF !CC JUMP dry;
{isr.load('P1',isr.MIX)}
CALL(P1);
{isr.load('P0',0xcc9124)}
R2=B[P0] (Z);
CC=R2==0; IF CC JUMP history_record;
R2+=-1; B[P0]=R2;
CC=R2==0; IF CC JUMP history_record;
R3=R2; R2=64; R2=R2-R3;
{isr.load('P1',isr.DATA+0x908)}
{isr.load('P2',isr.DATA+0x918)}
/* Linear dry-to-wet crossfade. Multiply separately before adding,
   so opposite-polarity full-scale samples cannot overflow. */
R0=[P2]; R1=[P1]; R1>>>=6; R0>>>=6;
R0*=R2; R1*=R3; R0=R0+R1; [P2]=R0;
R0=[P2+4]; R1=[P1+4]; R1>>>=6; R0>>>=6;
R0*=R2; R1*=R3; R0=R0+R1; [P2+4]=R0;
JUMP history_record;
dry:
{isr.copy_stereo(isr.DATA+0x908,isr.DATA+0x918)}
history_record:
{isr.load('P0',isr.DATA+0x918)}
R0=[P0]; R1=[P0+4];
R2=PACK(R1.H,R0.H);
{isr.load('P1',history.HEAD)}
R0=[P1]; P2=R0;
{isr.load('P0',history.RING)}
P0=P0+(P2 << 2);
[P0]=R2;
R0+=1; R0=R0.L (Z); [P1]=R0;
R1=[P1+4]; R2={history.COUNT} (Z);
R1+=1; R1=MIN(R1,R2); [P1+4]=R1;
UNLINK; RTS;
.balign 4
"""
    return isr.asm(source)

@contextmanager
def use58():
    with patch.object(base,'HOME',HOME),patch.object(base,'boot',boot58),patch.object(arm,'link',link58),patch.object(history,'dispatch',dispatch):
        yield
def verify(c):
    a=base.spi.ARM_OVERLAY_START
    assert len(BIN55)==len(c.dsp) and len(V55)==len(c.vsb)
    dif=[i for i,(x,y) in enumerate(zip(BIN57,c.dsp)) if x!=y]
    vs=[i+0x4f00 for i,(x,y) in enumerate(zip(V57,c.vsb)) if x!=y]
    print('changed sectors',list(map(hex,sorted(base.pair.service.differences(BIN57,c.dsp)))),'diff',len(dif))
    print('VSB delta',len(vs),list(map(hex,vs)))
    outside={i for i in dif if not a<=i<a+1664 and not a+5864<=i<a+6560}
    assert all(i in (0x7fffe,0x7ffff) or 0x81000<=i<0x8b000 for i in outside)
    assert c.dsp[:0x7fffe]==BIN57[:0x7fffe] and c.dsp[0x80000:0x81000]==BIN57[0x80000:0x81000]
    print('PASS factory DSP base and Controller code unchanged, changes confined to add-on')
    assert c.dsp[a+1632]==0x58 and c.vsb[256:270]==V55[256:270]
    assert not base.factory_word_sum(c.dsp)
    for prior in (BIN57,BIN56,BIN55,PRIOR,base.OLD):base.pair.verify(c.vsb,c.dsp,prior)
    print('PASS T5.8 pair checks')
if __name__=='__main__':
    with base.isolated():
        b,c=base.candidate()
        print(c.hashes)
        verify(c)
