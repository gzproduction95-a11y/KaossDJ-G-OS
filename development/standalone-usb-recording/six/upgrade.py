"""Replay the archived IPL and USb maintenance code, never open a device."""
from candidate import *
changes={0x1f000,0x70000,0x74000,0x78000,0x7f000,0x80000}
from check_duplex_install import (START,END,PACKET,replay,boot_choice,DUMP,compile_provisioning,
    fixture,OfflineSectorNOR,install,verify_display,SimulatedPowerLoss,ERASE)
from unittest import TestCase
from pathlib import Path

def test(new,goal,ipl):
    old=next(PRIOR.glob('*.vsb')).read_bytes()
    baseline=next(PRIOR.glob('*.bin')).read_bytes()
    factory=DUMP.read_bytes()
    assert len(new)==len(old)==45312 and new[:256]==old[:256]
    assert not sum(x[0] for x in iter_unpack('<H',new[256:]))%65536
    assert len(goal)==len(baseline)==983040
    assert {i for i in range(0,len(goal),4096) if goal[i:i+4096]!=baseline[i:i+4096]}==changes
    def packets(image):
        return [(a,image[256+a-START:256+a-START+PACKET]) for a in range(START,END,PACKET)]
    kernel=compile_provisioning(duplex=True)
    def operate(chip,vsb,target,source,restore=False):
        pipe,control,poll=fixture(vsb[256:],ipl,factory,target,kernel,chip,duplex=True)
        for addr,val in [(0x400fe1d0,0xfffffffe),(0x400fe200,0xffffffff),(0x400fe400,0xffffffff)]:
            pipe.cpu.mem_write(addr,pack('<I',val))
        verify_display(pipe)
        seen=[]
        def read_model(_,progress):
            for passno in (1,2):
                for n in (len(chip.data)//2,len(chip.data)):progress(passno,n,len(chip.data))
            return bytes(chip.data)
        count=install(control,vsb,factory if restore else target,factory,
                 [sha256(d).hexdigest() for d in (source,factory)],profile='duplex',
                 restore=restore,reader=read_model,wait=poll,start_write=lambda:None,
                 report=lambda fraction,label:seen.append((fraction,label)))
        fractions=[f for f,l in seen]
        assert fractions==sorted(fractions) and fractions[-1]==(.99 if count else .45)
        if count:
            for text in ('已发送 256/4096 字节','等待设备确认写入','回读校验扇区'):
                assert any(text in label for _,label in seen)
        return count
    for before,vsb,source,target in [(old,new,baseline,goal),(new,old,goal,baseline)]:
        status,installed,trace=replay(ipl,before[256:],packets(vsb))
        pages={a for op,a,_ in trace if op=='erase'}
        assert status=='complete' and installed==vsb[256:]
        assert all(not 0xc800<=a<0xcc00 for _,a,_ in trace)
        assert boot_choice(ipl,installed)=='application' and boot_choice(ipl,installed,force_ipl=True)=='IPL'
        for a in sorted(pages):
            status,torn,_=replay(ipl,before[256:],packets(vsb),cut=('erase',a))
            assert status=='cut' and boot_choice(ipl,torn)=='IPL'
            assert replay(ipl,torn,packets(before))[:2]==('complete',before[256:])
        print('PASS IPL',sha256(vsb).hexdigest()[:12],len(packets(vsb)),'packets, cuts after each erase',list(map(hex,sorted(pages))))
        chip=OfflineSectorNOR(source,duplex=True)
        assert operate(chip,vsb,target,source)==len(changes) and chip.data==target
        assert {int.from_bytes(e[1:],'big') for e in chip.events if e[0]==ERASE}==changes
        mutations=chip.mutations
        assert operate(chip,vsb,target,source)==0 and mutations==chip.mutations
        print('PASS USb, six changed sectors, progress and readback, no-op reinstall, mutations',mutations)
        if vsb!=new:continue
        for step in (2,mutations-1):
            cut=OfflineSectorNOR(source,duplex=True,cut_at=step)
            with TestCase().assertRaises(SimulatedPowerLoss):operate(cut,vsb,target,source)
            assert cut.data not in (source,target)
            recovered=OfflineSectorNOR(cut.data,duplex=True)
            assert operate(recovered,vsb,target,source,True)>0 and recovered.data==factory
            assert operate(recovered,vsb,target,source)>0 and recovered.data==target
            print('PASS simulated SPI interruption',step,'factory restore + reinstall')
if __name__=='__main__':
    vsb,target,stage,ipl,_=build6()
    print(sha256(vsb).hexdigest(),sha256(target).hexdigest())
    test(vsb,target,ipl)
