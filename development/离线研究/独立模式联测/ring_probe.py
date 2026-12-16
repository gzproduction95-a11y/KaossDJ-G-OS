"""Temporary post-initialization queue cap in Unicorn RAM. Leave stock image intact."""
from dma_watch import ROOT,STAGE_SECTOR,RELEASE_VSB,RELEASE_BIN,read_boot,run,playback_packet,Session
from check_recording import RECORD_STORAGE,RECORD_QUEUE,read
from unicorn import UC_HOOK_MEM_WRITE,UC_HOOK_MEM_READ,UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_PC
from unittest.mock import patch
from check_integrated import StartupPipe
from struct import unpack
from pack_bench import compile_test

def check():
    folder=ROOT/'固件交付/KDP8-R10.3'
    app=(folder/RELEASE_VSB).read_bytes()
    spi=(folder/RELEASE_BIN).read_bytes()
    boot=read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')
    stage=spi[STAGE_SECTOR:STAGE_SECTOR+3440]
    assert RECORD_STORAGE==0x2000334c
    old=Session.__init__
    startup=StartupPipe.__init__
    for limit in (128,64):
        for duplex,first,digital in [(True,False,True),(True,True,False),(False,False,False)]:
            state={};pcs=set();high=[]
            def prepare(pipe,*a,**kw):
                startup(pipe,*a,**kw)
                def before_clear(cpu,pc,size,user):
                    cpu.mem_write(RECORD_QUEUE+3,bytes([limit-1]))
                pipe.cpu.hook_add(UC_HOOK_CODE,before_clear,begin=0x834e,end=0x834e)
            def init(session,*a,**kw):
                old(session,*a,**kw)
                cpu=state['cpu']=session.cpu
                assert unpack('<I',read(cpu,RECORD_QUEUE+4,4))[0]==RECORD_STORAGE
                print('stock queue initialization',read(cpu,RECORD_QUEUE,4).hex())
                assert read(cpu,RECORD_QUEUE,4)==bytes([limit//2,0,limit//2,limit-1])
                def watch(c,access,addr,size,value,user):
                    if addr>=RECORD_STORAGE+1024:pcs.add(hex(c.reg_read(UC_ARM_REG_PC)))
                def fill(c,access,addr,size,value,user):
                    if addr<=RECORD_QUEUE+2<addr+size:high.append((value>>(8*(RECORD_QUEUE+2-addr)))&255)
                cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,watch,begin=RECORD_STORAGE,end=RECORD_STORAGE+2047)
                cpu.hook_add(UC_HOOK_MEM_WRITE,fill,begin=RECORD_QUEUE,end=RECORD_QUEUE+3)
                if limit==64:cpu.mem_write(RECORD_STORAGE+1024,b'\xa5'*1024)
            with patch.object(StartupPipe,'__init__',prepare),patch.object(Session,'__init__',init):
                run(app,spi,stage,boot,playback_packet,duplex=duplex,playback_first=first,digital=digital)
            print('frames',limit,'peak queue',max(high),'upper 1K access PCs',sorted(pcs))
            if limit==64:
                assert not pcs and read(state['cpu'],RECORD_STORAGE+1024,1024)==b'\xa5'*1024
                assert read(state['cpu'],RECORD_QUEUE+3,1)==b'\x3f'
            else:assert pcs
    print('PASS 3 capture scenarios x 2 capacities. Separate 4-bit algorithm plus table bytes',len(compile_test(4))+64)
if __name__=='__main__':check()
