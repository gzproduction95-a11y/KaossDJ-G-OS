"""Exercise R4 signed-pair checks, native staged writes and simulated power loss."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from struct import pack
from check_monitor_replay import (DUMP,ROOT,ARCHIVE,assemble,read_boot,restore_test,
    OfflineSectorNOR,fixture,compile_provisioning)
from offline_spi_nor import SimulatedPowerLoss
from r4_install import update,validate,TARGET,TARGET_SHA,checked,read_twice
from build_r4 import build


def main():
    p=ArgumentParser()
    p.add_argument('--assembler',required=True)
    p.add_argument('--objcopy',required=True)
    p.add_argument('--full',action='store_true')
    args=p.parse_args()
    with TemporaryDirectory() as tmp:
        vsb,target,*_=build(lambda src:assemble(src,args.assembler,args.objcopy,Path(tmp)))
    r3=checked(ROOT/'固件交付/KDP8-R2'/TARGET,TARGET_SHA)
    factory=DUMP.read_bytes()
    ipl=read_boot(ARCHIVE)
    app=vsb[256:]
    kernel=compile_provisioning(autocal=True)
    assert validate(target,factory,r3,target)==()
    case=TestCase()
    for bad in (factory, target[:-1],r3[:0x13000]+target[0x13000:]):
        with case.assertRaises(ValueError):
            validate(bad,factory,r3,target)
    for cut in (2,None):
        chip=OfflineSectorNOR(r3,autocal=True,cut_at=cut)
        pipe,control,poll=fixture(app,ipl,factory,target,kernel,chip,autocal=True)
        for at,n in ((0x400fe1d0,0xfffffffe),(0x400fe200,0xffffffff),(0x400fe400,0xffffffff)):
            pipe.cpu.mem_write(at,pack('<I',n))
        def submit(full=False):
            return update(control,factory,r3,target,reader=read_twice if full else lambda *_:bytes(chip.data),wait=poll)
        if cut:
            with case.assertRaises(SimulatedPowerLoss):
                submit()
            assert chip.data not in (r3,target,factory)
            restore_test(app,ipl,factory,target,initial=bytes(chip.data))
            print('Interrupted R3→R4 recovered via simulated A+B.')
        else:
            assert submit(args.full)==5 and chip.data==target
            old=chip.mutations
            # Fresh maintenance session after successful install.
            pipe,control,poll=fixture(app,ipl,factory,target,kernel,chip,autocal=True)
            for at,n in ((0x400fe1d0,0xfffffffe),(0x400fe200,0xffffffff),(0x400fe400,0xffffffff)):
                pipe.cpu.mem_write(at,pack('<I',n))
            assert submit()==0 and chip.mutations==old
            print('R3→R4 upgrade and zero-write repeat passed. Complete USB readback',args.full)


if __name__=='__main__':
    main()
