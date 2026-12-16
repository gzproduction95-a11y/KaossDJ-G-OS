"""Dual-deck candidate. Preserve factory Controller profile, B gain and DSP code."""
import sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent),str(HERE.parents[1]/'离线研究/独立模式联测')]
import build_duplex as base
from build_duplex import (ROOT,STOCK,assemble,thumb_branch,APP_ADDRESS,USB_CODE,
                          pack,pack_into,iter_unpack,sha256,TemporaryDirectory)
from capture_profile import duplex_configuration,descriptors
from check_dsp_trace_observer import assemble as blackfin
from envlab import ASM,OBJCOPY,SIM
PRIOR=ROOT/'固件交付/KDP8-R10.3'
VSB='KaossDJ_1.06_DualDeck_T1.vsb'
BIN='DualDeck_T1_DSP.bin'
def four(stock):
    data=list(descriptors(duplex_configuration(stock)))
    assert data[3].hex()=='0c2402010101000203000000'
    data[3]=data[3][:7]+bytes([4,0x33,0])+data[3][10:]
    assert data[16].hex()=='0b2402010203180180bb00'
    data[16]=data[16][:4]+b'\4'+data[16][5:]
    assert data[17].hex()=='090501052601010081'
    data[17]=data[17][:4]+pack('<H',588)+data[17][6:]
    return b''.join(data)
def link(stock,folder):
    return base.link_mcu_stage(stock,folder,source='dualdeck/runtime.c',configuration=four)
def build():
    old=next(PRIOR.glob('*.vsb')).read_bytes()
    oldbin=next(PRIOR.glob('*.bin')).read_bytes()
    assert sha256(old).hexdigest()=='0b99a7ea7f8657624edcb316bab9d6f408e1c3ab02b5916800f02c569edd4a42'
    assert sha256(oldbin).hexdigest()=='c7c1d93ccba8db04cba619cb272d9eb63c78a6bca2b77cb3157f382019331b4a'
    with TemporaryDirectory() as temp:
        folder=Path(temp)
        vsb,target,stage,boot,regions,entries=base.build(lambda code:blackfin(code,ASM,OBJCOPY,folder),folder,linker=link)
    assert target[:0x80000]==oldbin[:0x80000] and target[0x81000:]==oldbin[0x81000:]
    app=bytearray(vsb[256:])
    guard=USB_CODE+0x2c
    branch=assemble(HERE/'panel_guard.S',(f"GUARD={guard:#x}",f"PANEL_ENTRY={entries['panel_event']:#x}"))
    # R10.3 moved setup dispatch to GUARD_BASE. The superseded code ends
    # before its still-live DMA guard at USB_CODE+0x68.
    idx=guard-APP_ADDRESS
    assert len(branch)<=0x3c and app[idx:idx+0x3c]==old[256+idx:256+idx+0x3c]
    app[idx:idx+len(branch)]=branch
    pos=0xa018-APP_ADDRESS
    assert app[pos:pos+4]==thumb_branch(0xa018,0x7780,link=True)
    app[pos:pos+4]=thumb_branch(0xa018,guard,link=True)
    pack_into('<H',app,14,0)
    pack_into('<H',app,14,-sum(n for n, in iter_unpack('<H',app)) & 65535)
    assert app[0x7800:0x7c00]==STOCK.read_bytes()[256+0x7800:256+0x7c00]
    return vsb[:256]+app,target,stage,boot,entries
if __name__=='__main__':
    vsb,target,stage,boot,entries=build()
    print('RAM bytes',len(stage),'until stack floor',base.STACK_FLOOR-base.SUPERVISED_BASE-len(stage))
    print('VSB',sha256(vsb).hexdigest(),'BIN',sha256(target).hexdigest())
    prior=next(PRIOR.glob('*.vsb')).read_bytes()
    print('diff',sorted({hex((i-256+APP_ADDRESS)&~1023) for i,(x,y) in enumerate(zip(vsb,prior)) if x!=y}))
