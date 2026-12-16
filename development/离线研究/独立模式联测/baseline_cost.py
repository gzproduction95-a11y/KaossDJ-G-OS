"""Count Thumb instructions by modeled event, never assume one instruction per cycle."""
from dma_watch import ROOT,run,RELEASE_VSB,RELEASE_BIN,read_boot,STAGE_SECTOR,playback_packet,Session
from check_integrated import StartupPipe
from check_dma_capture import ISR
from check_master_usb_session import TIMER_COUNT,STOCK_UART_TASK
from check_duplex_mcu import UC_ARM_REG_R0,UC_ARM_REG_R1,GUARD_BASE
from unicorn import UC_HOOK_CODE
from unittest.mock import patch
from struct import pack

def cost():
    folder=ROOT/'固件交付/KDP8-R10.3'
    app=(folder/RELEASE_VSB).read_bytes()
    spi=(folder/RELEASE_BIN).read_bytes()
    boot=read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')
    stage=spi[STAGE_SECTOR:STAGE_SECTOR+3440]
    init=StartupPipe.__init__
    samples=[]
    active=0
    count=0
    def trace(c,addr,size,user):
        nonlocal count
        count+=1
    original=StartupPipe.service
    def observe(pipe,entry=None,**kw):
        nonlocal active
        if entry==ISR:
            active+=1
            last=count
        v=original(pipe,**kw) if entry is None else original(pipe,entry,**kw)
        if entry==ISR:samples[-1][0].append(count-last)
        return v
    def packet(pipe,*a,**kw):
        nonlocal active,count
        if not samples:pipe.cpu.hook_add(UC_HOOK_CODE,trace)
        else:
            samples[-1][1]=count
            assert active==12
        active=0;count=0
        samples.append([[],0])
        return playback_packet(pipe,*a,**kw)
    begin=Session.start
    def remember(session):
        nonlocal target
        target=session
        return begin(session)
    target=None
    with patch.object(StartupPipe,'service',observe),patch.object(Session,'start',remember):
        run(app,spi,stage,boot,packet,duplex=True,digital=True)
    samples[-1][1]=count  # includes diagnostic pages; excluded
    assert len(samples)==48
    stable=samples[8:-1]
    assert all(len(row)==12 for row,t in stable)
    print('R10.3 steady USB+SSI instruction counts, includes old playback, excludes setup and final diagnostics')
    print('PER_MS',len(stable),min(t for row,t in stable),max(t for row,t in stable))
    print('SSI0_2',*[max(col) for col in zip(*(row for row,t in stable))])
    print('OTHER_USB',max(t-sum(row) for row,t in stable))
    # isolated controls occurring while the duplex endpoints remain open
    cpu=target.cpu
    for kind in ('clock','tap down','tap up','idle'):
        samples2=[]
        for i in range(24):
            start=count
            if kind=='clock':
                cpu.reg_write(UC_ARM_REG_R1,0xfa if not i else 0xf8)
                target.pipe.service(GUARD_BASE+0x10)
            if kind.startswith('tap'):
                cpu.reg_write(UC_ARM_REG_R0,1<<29 if (i%2==0)==(kind=='tap down') else 0)
                cpu.reg_write(UC_ARM_REG_R1,0)
                target.pipe.service(0x9fc6)
                target.pipe.service(0x76d0)
            target.clock(83 if kind=='clock' else 4)
            samples2.append(count-start)
        print('SERVICE',kind,min(samples2),max(samples2))
if __name__=='__main__':cost()
