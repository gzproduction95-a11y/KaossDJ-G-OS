"""R9 install and stock restoration on the native TM4C maintenance code."""
from argparse import ArgumentParser
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from unittest import TestCase

from build_r9 import build
from check_monitor_replay import ARCHIVE, DUMP, ROOT, assemble, read_boot
from check_provisioning import compile_provisioning, fixture
from check_r8_install import verify_display
from offline_spi_nor import OfflineSectorNOR, SimulatedPowerLoss, ERASE
from r7_install import BIN as R7_BIN
from r8_install import BIN as R8_BIN
from r9_install import CHANGES, R7_SHA, R8_SHA, checked, read_twice, restore_storage, update, validate


def check(asm,full):
    vsb,target,*_=build(asm)
    factory=DUMP.read_bytes()
    r7=checked(ROOT/'固件交付/KDP8-R7'/R7_BIN,R7_SHA)
    r8=checked(ROOT/'固件交付/KDP8-R8'/R8_BIN,R8_SHA)
    ipl=read_boot(ARCHIVE)
    app=vsb[256:]
    kernel=compile_provisioning(probe=True)
    case=TestCase()

    def connect(chip):
        pipe,control,poll=fixture(app,ipl,factory,target,kernel,chip,probe=True)
        for address,word in ((0x400fe1d0,0xfffffffe),(0x400fe200,0xffffffff),(0x400fe400,0xffffffff)):
            pipe.cpu.mem_write(address,pack('<I',word))
        return pipe,control,poll

    assert validate(target,factory,target)==()
    for bad in (factory,target[:-1],r8[:0x7f000]+target[0x7f000:]):
        with case.assertRaises(ValueError):
            validate(bad,factory,target)

    for prior,digest in ((r7,R7_SHA),(r8,R8_SHA)):
        chip=OfflineSectorNOR(prior,probe=True)
        pipe,control,poll=connect(chip)
        if prior==r7:
            verify_display(pipe)
        read_model=lambda *_:bytes(chip.data)
        reader=read_twice if full and prior==r8 else read_model
        assert update(control,factory,target,reader=reader,wait=poll)==len(CHANGES[digest])
        assert chip.data==target
        erased={int.from_bytes(event[1:],'big') for event in chip.events if event[0]==ERASE}
        assert erased==set(CHANGES[digest])
        previous=chip.mutations
        _,control,poll=connect(chip)
        assert update(control,factory,target,reader=read_model,wait=poll)==0
        assert chip.mutations==previous
    print('R7 and R8 migrate directly. Repeating a completed install does not write.',flush=True)

    def recover(damaged):
        chip=OfflineSectorNOR(damaged,probe=True)
        _,control,poll=connect(chip)
        assert restore_storage(control,factory,reader=lambda *_:bytes(chip.data),wait=poll)>0
        assert chip.data==factory

    chip=OfflineSectorNOR(r8,probe=True,cut_at=2)
    _,control,poll=connect(chip)
    with case.assertRaises(SimulatedPowerLoss):
        update(control,factory,target,reader=lambda *_:bytes(chip.data),wait=poll)
    recover(chip.data)
    recover(target[:0x7f000]+bytes([255])*4096+target[0x80000:])
    print('A+B restored factory data after one torn program and after a missing DSP boot trailer.')
    print('Standard USB readback for the full R8 upgrade:',full)


if __name__=='__main__':
    parser=ArgumentParser()
    parser.add_argument('--assembler',required=True)
    parser.add_argument('--objcopy',required=True)
    parser.add_argument('--full',action='store_true')
    args=parser.parse_args()
    with TemporaryDirectory() as tmp:
        check(lambda text:assemble(text,args.assembler,args.objcopy,Path(tmp)),args.full)
