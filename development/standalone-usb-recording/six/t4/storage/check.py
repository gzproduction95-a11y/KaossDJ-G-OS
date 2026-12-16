"""Read-only project replay. No device opening or persistent target writes."""
from contextlib import contextmanager,ExitStack
from unittest.mock import patch as replace
from unittest import TestCase
from .service import *
from .layout import link,LOW,HIGH,CAPACITY,extract_region
from check_duplex_install import (START,END,PACKET,replay,boot_choice,fixture,
    OfflineSectorNOR,install,verify_display,SimulatedPowerLoss,ERASE)
from check_master_resident_startup import read_boot
from provision_session import provision_sector
import check_provisioning,provision_session,dsp_gui_install,offline_spi_nor

IPL=read_boot(next((ROOT/'incoming').glob('*KDJ5*preflight*.zip')))
HASH=lambda b:sha256(b).hexdigest()
tc=TestCase()


@contextmanager
def profile(target,prior=OLD):
    rows=sectors(target,prior)
    with ExitStack() as scope:
        for module in (check_provisioning,provision_session,dsp_gui_install,offline_spi_nor):
            scope.enter_context(replace.object(module,'DUPLEX_SECTORS',rows))
        scope.enter_context(replace.object(check_provisioning,'CHECKS',CHECKS))
        yield rows


def attach(chip,v,target,prior=OLD):
    rows=sectors(target,prior)
    pipe,control,poll=fixture(v[256:],IPL,FACTORY,target,kernel(len(rows)),chip,duplex=True)
    for addr,val in [(0x400fe1d0,0xfffffffe),(0x400fe200,0xffffffff),(0x400fe400,0xffffffff)]:
        pipe.cpu.mem_write(addr,pack('<I',val))
    verify_display(pipe)
    return control,poll


def operate(chip,v,target,prior=OLD,restore=False):
    control,poll=attach(chip,v,target,prior)
    def read_model(_,progress):
        for i in (1,2):
            for n in (len(chip.data)//2,len(chip.data)):
                progress(i,n,len(chip.data))
        return bytes(chip.data)
    seen=[]
    calls=[]
    goal=FACTORY if restore else target
    allowed = [HASH(prior),HASH(FACTORY)]
    if prior==OLD and target!=OLD:
        allowed.append(HASH(T1))
    count=install(control,v,goal,FACTORY,allowed,profile='duplex',
                 restore=restore,reader=read_model,wait=poll,start_write=lambda:calls.append(1),
                 report=lambda fraction,label:seen.append((fraction,label)))
    fractions=[f for f,_ in seen]
    assert fractions==sorted(fractions) and fractions[-1]==(.99 if count else .45)
    if count:
        assert calls==[1]
        for word in ('已发送 256/4096 字节','等待设备确认写入','回读校验扇区'):
            assert any(word in label for _,label in seen)
    else:
        assert not calls
    assert chip.data==goal
    return count


def checks(v,target,prior=OLD):
    rows=sectors(target,prior)
    first=rows[0]
    valid=bytes(target[first:first+4096])
    def run(chip,data=valid,restore=False):
        control,poll=attach(chip,v,target,prior)
        assert control(0x40,0xe8,len(rows),0,0) is None
        assert control(0x40,0xe8,0,2,0) is None
        provision_sector(control,0,data,restore=restore,wait=poll,duplex=True)
    for kwargs,expected in [
        ({'identity':bytes.fromhex('c22014')},5),
        ({'protected':True},4),
        ({'sfdp':bytes(0x60)},11),
        ({'sfdp':offline_spi_nor.MX25L1606E_12G_SFDP[:0x50]+bytes(4)},11),
        ({'silent_at':1},8),
        ({'silent_at':2},9)]:
        chip=OfflineSectorNOR(FACTORY,duplex=True,**kwargs)
        with tc.assertRaisesRegex(RuntimeError,'错误码 '+str(expected)+'$'):run(chip)
        if 'silent_at' not in kwargs:assert chip.mutations==0
    for restore in (False,True):
        chip=OfflineSectorNOR(FACTORY,duplex=True)
        with tc.assertRaisesRegex(RuntimeError,'错误码 2$'):run(chip,bytes(4096),restore)
        assert chip.mutations==0
    bad=bytearray(FACTORY)
    bad[first]^=1
    chip=OfflineSectorNOR(bad,duplex=True)
    with tc.assertRaisesRegex(RuntimeError,'错误码 12$'):run(chip)
    assert not chip.mutations
    chip=OfflineSectorNOR(FACTORY,duplex=True)
    chip.wel=True
    run(chip)
    assert chip.data[first:first+4096]==valid
    mutations=chip.mutations
    run(chip)
    assert chip.mutations==mutations
    print('PASS bounded EP0, stale WEL, no-op, CRC both directions, source mismatch, JEDEC, SFDP, protection, silent erase/program')


def verify_ipl(old,new):
    def packets(img):
        return [(a,img[256+a-START:256+a-START+PACKET]) for a in range(START,END,PACKET)]
    status,installed,trace=replay(IPL,old[256:],packets(new))
    assert status=='complete' and installed==new[256:]
    assert all(not 0xc800<=a<0xcc00 for _,a,_ in trace)
    assert boot_choice(IPL,installed)=='application' and boot_choice(IPL,installed,force_ipl=True)=='IPL'
    pages={a for op,a,_ in trace if op=='erase'}
    for page in pages:
        status,torn,_=replay(IPL,old[256:],packets(new),cut=('erase',page))
        assert status=='cut' and boot_choice(IPL,torn)=='IPL', f'interrupted page {page:#x}'
        assert replay(IPL,torn,packets(old))[:2]==('complete',old[256:])
    print('PASS IPL',HASH(new),len(packets(new)),'packets, every erase interruption',list(map(hex,sorted(pages))))


def replay_pair(v,target,rollback=None,*,faults=True,ipl=True):
    if rollback is None:
        rollback=patch(T33,OLD,target)
    verify(v,target)
    verify(rollback,OLD,target)
    print('PAIR',HASH(v),HASH(target),'rollback',HASH(rollback),HASH(OLD))
    if ipl:
        verify_ipl(T33,v)
        verify_ipl(v,rollback)
        verify_ipl(v,(ROOT/'official/KaossDJ_v0106.vsb').read_bytes())
    for app,goal,prior in ((v,target,OLD),(rollback,OLD,target)):
        with profile(goal,prior) as rows:
            diff=differences(goal,prior)
            print('sectors',len(rows),'changed',len(diff),[hex(a) for a in sorted(diff)])
            chip=OfflineSectorNOR(prior,duplex=True)
            assert operate(chip,app,goal,prior)==len(diff)
            assert {int.from_bytes(e[1:],'big') for e in chip.events if e[0]==ERASE}==diff
            n=chip.mutations
            assert operate(chip,app,goal,prior)==0 and chip.mutations==n
            print('PASS USb, progress, per-sector native readback, no-op, mutations',n)
            if app!=v:continue
            if faults:
                checks(v,target)
                for step in (2,n-1):
                    cut=OfflineSectorNOR(prior,duplex=True,cut_at=step)
                    with tc.assertRaises(SimulatedPowerLoss):operate(cut,app,goal,prior)
                    assert cut.data not in (prior,goal)
                    restart=OfflineSectorNOR(cut.data,duplex=True)
                    assert operate(restart,app,goal,prior,restore=True)>0 and restart.data==FACTORY
                    assert operate(restart,app,goal,prior)>0 and restart.data==goal
                    print('PASS SPI interruption',step,'factory restore + reinstall')
            else:
                assert operate(chip,app,goal,prior,restore=True)>0
                print('PASS factory DSP restore')


def smoke():
    import sys
    from random import Random
    rand=Random(901)
    for n in (4,4400,8600,CAPACITY):
        block=rand.randbytes(n)
        goal=link(OLD,{LOW:block})
        assert extract_region(goal,2,LOW,n)==block
    with tc.assertRaises(ValueError): link(OLD,{LOW:rand.randbytes(CAPACITY+4)})
    with tc.assertRaises(ValueError): link(OLD,{LOW:4,LOW+2:4})
    with tc.assertRaises(ValueError): link(OLD,{HIGH:4})
    print('PASS Blackfin capacity',CAPACITY,'payload verification + invalid block rejection')
    v=patch(T33,goal)
    if 'all' in sys.argv:
        replay_pair(v,goal)
        return
    with profile(goal):
        if 'install' in sys.argv:
            chip=OfflineSectorNOR(OLD,duplex=True)
            print('sectors',operate(chip,v,goal),'mutations',chip.mutations)
        checks(v,goal)

def main():
    import sys
    if len(sys.argv)==1 or sys.argv[1] in ('all','install'):
        smoke()
        return
    from .heap import heap
    if len(sys.argv) not in (3,4):
        raise SystemExit('usage: python -m storage.check [all | install | T4.vsb T4.bin [rollback.vsb]]')
    v,b=map(lambda p: Path(p).read_bytes(),sys.argv[1:3])
    rollback=Path(sys.argv[3]).read_bytes() if len(sys.argv)==4 else None
    heap(b)
    replay_pair(v,b,rollback)
if __name__=='__main__':main()
