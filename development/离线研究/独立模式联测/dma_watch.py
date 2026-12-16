"""Replay unmodified archived R10.3 in Unicorn with the existing synthetic board."""
import envlab
from envlab import ROOT
from hashlib import sha256
from check_duplex_mcu import playback_packet,STAGE_SECTOR
from check_duplex_capture_irq import run
from check_integrated import StartupPipe,DMA_TABLE
from build_duplex import read_boot,RELEASE_VSB,RELEASE_BIN
from unittest.mock import patch
from unicorn import UC_HOOK_MEM_WRITE,UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC
from check_master_usb_session import Session

def check():
    folder=ROOT/'固件交付/KDP8-R10.3'
    app=(folder/RELEASE_VSB).read_bytes()
    spi=(folder/RELEASE_BIN).read_bytes()
    boot=read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')
    assert sha256(app).hexdigest()=='0b99a7ea7f8657624edcb316bab9d6f408e1c3ab02b5916800f02c569edd4a42'
    assert sha256(spi).hexdigest()=='c7c1d93ccba8db04cba619cb272d9eb63c78a6bca2b77cb3157f382019331b4a'
    stage=spi[STAGE_SECTOR:STAGE_SECTOR+3440]
    init=StartupPipe.__init__
    for duplex,first,digital in [(False,False,False),(True,True,False),(True,False,True)]:
        use=set();enabled=set();table=set();tail=set();live=False;configs=set();hw=[]
        def descriptor(cpu,access,a,n,v,_):
            if v:table.add((a-DMA_TABLE)//16%32)
        def writes(cpu,access,a,n,v,_):
            if a==0x400ff028:enabled.update(k for k in range(32) if v>>k&1)
            if 0x400ff510<=a<0x400ff520:configs.add((hex(a),hex(v)))
        def mem(cpu,access,a,n,v,_):
            pc=cpu.reg_read(UC_ARM_REG_PC)
            if not live:return
            if a>=0x20002b4c:
                if a+n>0x20002b4c+1152:tail.add(hex(pc))
            else:use.add(a+n)
        def start(self,*args,**kwargs):
            init(self,*args,**kwargs)
            cpu=self.cpu
            hw.append(cpu)
            cpu.hook_add(UC_HOOK_MEM_WRITE,descriptor,begin=DMA_TABLE,end=DMA_TABLE+1023)
            cpu.hook_add(UC_HOOK_MEM_WRITE,writes,begin=0x400ff000,end=0x400fffff)
            for lo,size in ((0x20002b4c,2048),(0x2000078c,588*3)):
                cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,mem,begin=lo,end=lo+size-1)
        begin=Session.start
        def activate(session,*args,**kwargs):
            nonlocal live
            live=True
            return begin(session,*args,**kwargs)
        with patch.object(StartupPipe,'__init__',start),patch.object(Session,'start',activate):
            run(app,spi,stage,boot,playback_packet,duplex=duplex,playback_first=first,digital=digital)
        print('nonzero descriptors',sorted(table),'enabled',sorted(enabled),'CHMAP',sorted(configs),
              'upper 896-byte access PCs',sorted(tail),'highest input end',hex(max(use,default=0)))
        assert len(hw)==1
        assert not (enabled|table)&{9,23}
        assert {26,28}<=table and 28 in enabled and (26 in enabled)==duplex
        for ch in (9,23):
            for base in (DMA_TABLE,DMA_TABLE+512):
                assert not any(hw[0].mem_read(base+16*ch,16))
        print('PASS unused 9/23 primary and alternate in this run')
if __name__=='__main__':check()
