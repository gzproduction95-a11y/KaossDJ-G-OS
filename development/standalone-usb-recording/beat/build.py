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
REF=ROOT/'固件交付/KDP8-R10.3'
PRIOR=ROOT/'固件交付/DualDeck-T1'
FLOOR=0x20005a58
VSB='KaossDJ_1.06_DualDeck_T2.vsb'
BIN='DualDeck_T2_DSP.bin'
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
    return base.link_mcu_stage(stock,folder,source='beat/runtime.c',configuration=four,stack_floor=FLOOR)
def build():
    old=next(REF.glob('*.vsb')).read_bytes()
    oldbin=next(REF.glob('*.bin')).read_bytes()
    assert sha256(old).hexdigest()=='0b99a7ea7f8657624edcb316bab9d6f408e1c3ab02b5916800f02c569edd4a42'
    assert sha256(oldbin).hexdigest()=='c7c1d93ccba8db04cba619cb272d9eb63c78a6bca2b77cb3157f382019331b4a'
    with TemporaryDirectory() as temp:
        folder=Path(temp)
        vsb,target,stage,boot,regions,entries=base.build(lambda code:blackfin(code,ASM,OBJCOPY,folder),folder,linker=link)
    assert target[:0x80000]==oldbin[:0x80000] and target[0x81000:]==oldbin[0x81000:]
    app=bytearray(vsb[256:])
    guard=USB_CODE+0x2c
    branch=assemble(HERE/'guard.S',(f"GUARD={guard:#x}",f"PANEL_ENTRY={entries['panel_event']:#x}"))
    # R10.3 moved setup dispatch to GUARD_BASE. The superseded code ends
    # before its still-live DMA guard at USB_CODE+0x68.
    idx=guard-APP_ADDRESS
    assert len(branch)<=0x3c and app[idx:idx+0x3c]==old[256+idx:256+idx+0x3c]
    app[idx:idx+len(branch)]=branch
    assert guard==0xea38 and branch[40:44]==app[0x7780-APP_ADDRESS:0x7784-APP_ADDRESS]
    app[0x7780-APP_ADDRESS:0x7784-APP_ADDRESS]=thumb_branch(0x7780,guard)
    for site,orig,lit,table,alias,name in ((0xdbcc,0x3d40,0xdc28,0xfa9c,0x47d0,'tap'),(0xdc34,0x3da8,0xdc98,0xfa88,0x47bc,'scale')):
        off=site-APP_ADDRESS
        image=bytearray(boot[orig:orig+104])
        assert image[lit-site:lit-site+4]==pack('<I',alias)
        assert boot[alias:alias+20]==app[table-APP_ADDRESS:table-APP_ADDRESS+20]
        pack_into('<I',image,lit-site,table)
        assert image==app[off:off+104]
        code=assemble(HERE/(name+'.S'))
        assert len(code)<=100
        app[off:off+4+len(code)]=thumb_branch(site,orig)+code
    pack_into('<H',app,14,0)
    pack_into('<H',app,14,-sum(n for n, in iter_unpack('<H',app)) & 65535)
    assert app[0x7800:0x7c00]==STOCK.read_bytes()[256+0x7800:256+0x7c00]
    return vsb[:256]+app,target,stage,boot,entries
if __name__=='__main__':
    vsb,target,stage,boot,entries=build()
    print('RAM bytes',len(stage),'until stack floor',FLOOR-base.SUPERVISED_BASE-len(stage))
    print('VSB',sha256(vsb).hexdigest(),'BIN',sha256(target).hexdigest())
    prior=next(PRIOR.glob('*.vsb')).read_bytes()
    print('diff',sorted({hex((i-256+APP_ADDRESS)&~1023) for i,(x,y) in enumerate(zip(vsb,prior)) if x!=y}))
