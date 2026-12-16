"""Differential loader regression. Actual UART, FX worker, loader and sample routine.

Run the dispatcher while the factory loader polls. We model RTOS scheduling,
hardware DMA and L1 relocation, NOT an exact realtime interval. No fixture
write is allowed to satisfy the loader's request at 0xff801f10.
"""
from functools import lru_cache
from struct import pack, unpack_from, iter_unpack
from dataclasses import replace
from types import SimpleNamespace
from pathlib import Path
import audio
from audio import C, engine, prepare, select, send, pump, start, stop, execute, STATE
from build59 import base, isr, V58, BIN58, dispatch58
from side import asm
load = isr.load
WAIT, MASK, HANDLER, LOG = 0xffa0844c, 0xff801f10, 0xccaa00, 0xccad00
DRY, OUT = isr.DATA+0x908, isr.DATA+0x918
LIMIT=32
L,R=0x11440000,0xf3340000
@lru_cache(None)
def fixture(frames):
    # Time-slice only the poll sleeps (ticks=1). No writes to the mask.
    # Stop the sim at a bounded number of retries, never unlock the worker.
    return asm('.text\n'+load('P1',HANDLER)+'\nJUMP(P1);\n'),asm(f""".text
 CC=R0==1; IF CC JUMP waiting;
 R0=0; RTS;
waiting:
 LINK 12;
 [--SP]=(R7:4,P5:3);
 SP+=-12;
 {load('P3',LOG)}
 {load('P4',MASK)}
 {load('P5',STATE)}
 R0=B[P5+14](Z);
 CC=R0==0; IF CC JUMP play;
 R5=[P3]; R5+=1; [P3]=R5;
 R0=[FP+4]; [P3+4]=R0;
 R0=[P4]; [P3+8]=R0;
 R4={LIMIT}; CC=R5<R4; IF CC JUMP play;
 R0=0xee (Z); OUTC R0;
 R0=B[P5+8](Z); OUTC R0; R0=B[P5+14](Z); OUTC R0;
 R0=[P4]; OUTC R0;
 R0=[P3+4]; OUTC R0; R0>>=8; OUTC R0; R0>>=8; OUTC R0;
 R0=0; .short {C.HALT};
play:
 R7={frames} (Z);
frame:
 {load('P0',DRY)}
 {load('R0',L)}
 {load('R1',R)}
 [P0]=R0; [P0+4]=R1;
 {isr.invoke(isr.DATA,isr.WORK,isr.BASE)}
 R0=B[P5+14](Z);
 CC=R0==0; IF CC JUMP next;
 {load('P0',OUT)}
 R0=[P0]; R1=[P0+4];
 {load('R2',L)}
 {load('R3',R)}
 R0=R0^R2; R1=R1^R3; R0=R0|R1; R1=[P3+12]; R0=R0|R1; [P3+12]=R0;
next:
 R7+=-1; CC=R7==0; IF !CC JUMP frame;
 SP+=12;
 (R7:4,P5:3)=[SP++];
 UNLINK; R0=0; RTS;
""")
@lru_cache(None)
def play(nframes):
    return asm(f""".text
 LINK 12;
 [--SP]=R7; SP+=-12;
 R7={nframes} (Z);
again:
 {isr.invoke(isr.DATA,isr.WORK,isr.BASE)}
 R7+=-1; CC=R7==0; IF !CC JUMP again;
 SP+=12; R7=[SP++];
 UNLINK;
""")
def select_image(b,c,old):
    if old:
        audio.c=replace(c,vsb=V58,dsp=BIN58)
        blocks=dict(b.blocks)
        blocks[isr.BASE]=dispatch58()
        offset=c.dsp.index(blocks[base.controller.BASE])
        size=int.from_bytes(BIN58[offset-8:offset-4],'little')
        blocks[base.controller.BASE]=base.extract_region(BIN58,2,base.controller.BASE,size)
        audio.b=SimpleNamespace(patches=b.patches,blocks=blocks)
    else:
        audio.b,audio.c=b,c
def panel(owner,fx):
    from t5.panel.check_panel import start as press, stop as release
    return press(owner,fx),release(owner)
def feed(wire):
    assert wire and len(wire)%3==0
    code=b''
    for status,cc,value in iter_unpack('BBB',wire):
        assert status==0xb6
        code+=send(cc,value)
    return code+pump()
def run(owner,fx,*,native=1,old=False,frames=12,wire=None,held=False):
    im,put,code=prepare()
    jump,im[HANDLER]=fixture(frames)
    put(WAIT,jump)
    im[LOG]=bytes(16)
    def bind(n):return engine.bind_factory(engine.preset(n))
    def snapshot():return C.readout(((STATE,40),(LOG,16),(MASK,4)))
    def gate(v):return send(0x5c,v)+pump()
    code+=select(native)+pump()+bind(native)+play(96)
    code+=send(0xc,64)+pump()+send(0xd,64)+pump()+gate(127)+play(32)
    if not held:code+=gate(0)+play(96)
    # A full idle period first. No task is initially waiting on a prior program.
    code+=snapshot()
    on,off=wire or panel(owner,fx)
    reload=old or held or native!=fx or fx>=66
    code+=feed(on)+(bind(fx) if reload else b'')+play(96)+snapshot()
    code+=feed(off)+(bind(native) if (old or held) and native!=fx else b'')+play(96)+snapshot()
    code+=gate(0)+play(96)+snapshot()+C.halfwords(0x6000,C.HALT)
    out=execute(im,code,240000000)
    assert len(out)>=60 and out[8]==0 and out[14]==0 and out[56:60]==bytes(4), (native,owner,fx,len(out),out[:60].hex())
    if old:
        assert len(out)==67 and out[60:63]==bytes((0xee,owner+1,1)) and out[63]!=0,(owner,fx,len(out),out[60:].hex())
        site=int.from_bytes(out[64:67],'little')
        assert site in (0xadd58e,0xadd484,0xadef60,0xadd4e4),hex(site)
        return f'WAIT owner={owner+1} fx={fx} mask={out[63]:#x} pc={site:#x} pending at poll {LIMIT}'
    assert len(out)==240,(owner,fx,len(out),out[-7:].hex())
    rows=[out[i:i+60] for i in range(0,len(out),60)]
    for i,r in enumerate(rows):
        waits,site,busy,wrong,rest=unpack_from('<5I',r,40)
        assert r[14]==r[15]==r[36]==0 and r[28:32]==r[32:36],(i,owner,fx,r.hex())
        assert not rest and not wrong,(i,owner,fx,hex(wrong),hex(rest))
        if i and reload:assert 0<waits<LIMIT and busy,(i,owner,fx,r.hex())
        if not reload:assert not waits
        assert r[37]==int(i>=2 and not held)
    assert rows[1][8]==owner+1 and rows[1][12]==fx-1 and rows[1][31]==fx-1
    assert not rows[2][8] and bool(rows[2][4]&4)==held and not rows[3][4]&4
    assert rows[2][5]==native-1 and rows[3][8]==0
    assert unpack_from('<I',rows[2],24)[0]==int(reload)+int(held and native!=fx)
    assert rows[2][40:44]==rows[1][40:44] or held
    return waits
def suite(b,c):
    print('Test pair',c.hashes[:2])
    fixtures=[(2,42),(1,52),(3,42),(8,17),(0,42)]
    select_image(b,c,True)
    for k,n in fixtures:print('2.0.1',run(k,n,old=True))
    select_image(b,c,False)
    for k,n in fixtures:print('2.0.3',k,n,'PASS presses and releases, polls',run(k,n))
    print('PASS old stalls, new returns with original wait conditions')
    for nframes in (1,4,48):
        for k,n in fixtures:
            print('2.0.3',k,n,nframes,'frames/poll, held pad, polls',run(k,n,frames=nframes,held=True))
    print('PASS scheduling variations and held pad')
    results=[run(n%9,n,held=False) for n in range(1,87)]
    print('PASS native release without extra load for all 86 programs')
    results.extend(run(n%9,n,held=True) for n in (1,13,15,46,52,53,58,62,66,77,80,83,86))
    print('PASS 86/86 preset press and release, real loader, original poll, dry samples intact. Polls',min(results),max(results))
if __name__=='__main__':
    with base.isolated():
        suite(*base.candidate())
