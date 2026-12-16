"""Run two real side decoders, T5 ARM stage and native UART queue, no external IO."""
from verify import target
from t5.storage.regression import inherited
from t5.panel.check_panel import PanelDesk,A_KEYS,B_KEYS,mask,start,stop,m,position
from t5.panel.link import STATE,CODE
from unicorn import UC_HOOK_CODE,UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC,UC_ARM_REG_R0
from pathlib import Path
from itertools import product

def report(d, keys=0, wheels=(0,0), sliders=(0,0)):
    a=(keys & 65535).to_bytes(2,'big')
    b=(keys>>16).to_bytes(2,'big')
    def chk(s):return s+bytes([sum(s)&255])
    d.c.mem_write(0x20001bbc,chk(bytes((*sliders,*wheels)))+chk(b))
    d.c.mem_write(0x20001bd8,bytes(6)+chk(a))
    d.run(0xa03c)
    d.run(0xa120)
    d.run(0x76d0)

def run(c,guard=False):
    with inherited(c):
        for count,side,name in product([4,6],[0,1],['Play','Cue','Sync']):
            d=PanelDesk(count)
            events=[]
            keyset=(A_KEYS,B_KEYS)[side]
            key=mask(keyset,name)
            def watch(cpu,*args):
                value=cpu.reg_read(UC_ARM_REG_R0)
                events.append(((value>>8)&255,value>>24))
            d.c.hook_add(UC_HOOK_CODE,watch,begin=0x7780,end=0x7780)
            delegated=[]
            def next_stage(cpu,*args):
                delegated.append((cpu.reg_read(UC_ARM_REG_R0)>>8)&255)
            addr=c.entries["panel_event"]&~1
            d.c.hook_add(UC_HOOK_CODE,next_stage,begin=addr,end=addr)
            for k in (0,key,key,0,0): report(d,k)
            assert events==[(keyset[name][1],127),(keyset[name][1],0)],events
            assert not d.wire,d.wire.hex()
            assert delegated==([] if guard else [keyset[name][1]]*2),delegated
            state=m.read(d.c,STATE,48)
            assert not any(state[:3]+state[18:28]),state.hex()
            assert m.read(d.c,CODE,STATE-CODE)==c.dsp[0x8b000:0x8b000+STATE-CODE]
            print('PASS',count,'AB'[side],name,'press/hold/release',events,'UART',len(d.wire),'bytes SP',d.finish())
        for count in (4,6):
            d=PanelDesk(count)
            for w in [(0,0),(94,0),(94,103),(94,103),(0,103),(0,0)]:report(d,wheels=w)
            assert d.wire==start(1,52)+start(2,75)+stop(1)+stop(2),d.wire.hex()
            print('PASS wheels',count,d.wire.hex(),d.finish())

if __name__=='__main__':
    c=target()[1]
    base=Path(__file__).resolve().parents[4]/'固件交付'/'DualDeck-T5'
    assert c.vsb==next(base.glob('*.vsb')).read_bytes() and c.dsp==next(base.glob('*.bin')).read_bytes()
    print(c.hashes)
    run(c)
