"""Exercise R8 signed-pair checks, native staged writes and simulated power loss."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from struct import pack
from unicorn import UC_HOOK_MEM_WRITE
from check_recording import read
from check_monitor_replay import (DUMP,ROOT,ARCHIVE,assemble,read_boot,restore_test,
    OfflineSectorNOR,fixture,compile_provisioning)
from offline_spi_nor import SimulatedPowerLoss
from r8_install import update,validate,TARGET,TARGET_SHA,checked,read_twice
from build_r8 import build


def verify_display(pipe):
    cpu=pipe.cpu
    assert read(cpu,0x20002a00,4)==pack('<I',0x20002a04)
    for row in range(5):
        assert read(cpu,0x20002a04+8*row,4)==bytes.fromhex('00 7c 75 3e')
    for address in (0x40025000,0x40026000):
        if not any(a<=address<=b for a,b,_ in cpu.mem_regions()):
            cpu.mem_map(address,0x1000)
    # Exercise the original timer and GPIO scan. Model only the timer ROM ack.
    table,ack=0x01000fe0,0x01000fe8
    cpu.mem_write(0x0100003c,pack('<I',table))
    cpu.mem_write(table,pack('<I',ack|1))
    cpu.mem_write(ack,bytes.fromhex('70 47'))
    cpu.mem_write(0x20004364,bytes(4))
    segments=set()
    def observe(cpu,kind,address,size,value,user_data):
        if value:
            segments.add(value)
    hook=cpu.hook_add(UC_HOOK_MEM_WRITE,observe,begin=0x400263fc,end=0x400263ff)
    try:
        for _ in range(64):
            pipe.service(0xcd0a)
    finally:
        cpu.hook_del(hook)
    assert {0x3e,0x75,0x7c}<=segments,segments
    print('A+B service boot published USb. Native display IRQ drove all three glyphs.')


def main():
    p=ArgumentParser()
    p.add_argument('--assembler',required=True)
    p.add_argument('--objcopy',required=True)
    p.add_argument('--full',action='store_true')
    args=p.parse_args()
    with TemporaryDirectory() as tmp:
        vsb,target,*_=build(lambda src:assemble(src,args.assembler,args.objcopy,Path(tmp)))
    r7=checked(ROOT/'固件交付/KDP8-R7'/TARGET,TARGET_SHA)
    factory=DUMP.read_bytes()
    ipl=read_boot(ARCHIVE)
    app=vsb[256:]
    kernel=compile_provisioning(autocal=True)
    sample=OfflineSectorNOR(r7,autocal=True)
    display_pipe,_,_=fixture(app,ipl,factory,target,kernel,sample,autocal=True)
    verify_display(display_pipe)

    assert validate(target,factory,r7,target)==()
    case=TestCase()
    for bad in (factory, target[:-1],r7[:0x6f000]+target[0x6f000:]):
        with case.assertRaises(ValueError):
            validate(bad,factory,r7,target)
    for cut in (2,None):
        chip=OfflineSectorNOR(r7,autocal=True,cut_at=cut)
        pipe,control,poll=fixture(app,ipl,factory,target,kernel,chip,autocal=True)
        for at,n in ((0x400fe1d0,0xfffffffe),(0x400fe200,0xffffffff),(0x400fe400,0xffffffff)):
            pipe.cpu.mem_write(at,pack('<I',n))
        def submit(full=False):
            return update(control,factory,r7,target,reader=read_twice if full else lambda *_:bytes(chip.data),wait=poll)
        if cut:
            with case.assertRaises(SimulatedPowerLoss):
                submit()
            assert chip.data not in (r7,target,factory)
            restore_test(app,ipl,factory,target,initial=bytes(chip.data))
            print('Interrupted R7→R8 recovered via simulated A+B.')
        else:
            assert submit(args.full)==2 and chip.data==target
            old=chip.mutations
            # Fresh maintenance session after successful install.
            pipe,control,poll=fixture(app,ipl,factory,target,kernel,chip,autocal=True)
            for at,n in ((0x400fe1d0,0xfffffffe),(0x400fe200,0xffffffff),(0x400fe400,0xffffffff)):
                pipe.cpu.mem_write(at,pack('<I',n))
            assert submit()==0 and chip.mutations==old
            print('R7→R8 upgrade and zero-write repeat passed. Complete USB readback',args.full)


if __name__=='__main__':
    main()
