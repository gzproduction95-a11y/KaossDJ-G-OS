"""Run original IPL, linked DSP and MCU with simulated peripherals."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
from build_master_monitor import build
from check_master_combined import (wire_test, ARCHIVE, read_boot, STOCK, ROOT, AUTO_DELAY,
    test_key_precedence, test_update_entry, test_mode_callers, check_mode_initialization,
    check_panel_masks, check_maps, test, usb, fixture, OfflineSectorNOR, compile_provisioning)
from check_master_hardware_replay import read_record, check_captured_wiring
from check_dsp_master_block_gate import resident_image
from check_dsp_master_runtime import DUMP, source
from check_dsp_trace_observer import assemble
from extract_dsp_region import extract_region
from check_ep0 import request
from master_mac import MONITOR_SHA, VSB_SHA, VSB, checked, identify, workflow, load
from check_spi_diagnostic import test_controller_support
from build_spi_diagnostic import standalone_chord


def boot_test(ipl,app,*,r4=False,r5=False,r6=False,r7=False,r8=False,r9=False):
    from check_readback_ipl_receiver import END, IPL_PAGE, PACKET, START, boot_choice, replay
    prev=checked(ROOT/'固件交付/KDP8-R2'/VSB,VSB_SHA)[256:]
    pages={0x5000,0xf000,0xf400}
    if r4:
        prev=checked(next((ROOT/'固件交付/KDP8-R3').glob('*.vsb')),MONITOR_SHA)[256:]
        pages={0x5000,0xe000,0xf000}
    if r5:
        from r4_install import APP_SHA,VSB as R4_VSB
        prev=checked(ROOT/'固件交付/KDP8-R4'/R4_VSB,APP_SHA)[256:]
        pages={0x5000,0xe000,0xf000}
    if r6:
        from r5_install import APP_SHA,VSB as R5_VSB
        prev=checked(ROOT/'固件交付/KDP8-R5'/R5_VSB,APP_SHA)[256:]
        pages={0x5000,0xe000,0xf000}
    if r7:
        from r6_install import APP_SHA,VSB as R6_VSB
        prev=checked(ROOT/'固件交付/KDP8-R6'/R6_VSB,APP_SHA)[256:]
        pages={0x5000,0xd000,0xe000,0xf000}
    if r8:
        from r7_install import APP_SHA,VSB as R7_VSB
        prev=checked(ROOT/'固件交付/KDP8-R7'/R7_VSB,APP_SHA)[256:]
        pages={0x5000,0xd800,0xdc00,0xe000,0xf000,0xf400,0xf800}
    if r9:
        from r8_install import APP_SHA,VSB as R8_VSB
        prev=checked(ROOT/'固件交付/KDP8-R8'/R8_VSB,APP_SHA)[256:]
        pages={0x5000,0xdc00,0xe000,0xf000,0xf400}
    for before,after in ((prev,app),(app,prev),(app,STOCK.read_bytes()[256:])):
        packets=[(a,after[a-START:a-START+PACKET]) for a in range(START,END,PACKET)]
        state,written,ops=replay(ipl,before,packets)
        assert state=='complete' and written==after
        assert boot_choice(ipl,written)=='application' and boot_choice(ipl,written,force_ipl=True)=='IPL'
        assert all(a!=IPL_PAGE for _,a,_ in ops)
        if after==app or after==prev:
            assert {a for _,a,_ in ops}==pages
        for kind,addr,_ in (ops[0],ops[len(ops)//2-1],ops[-2]):
            state,partial,_=replay(ipl,before,packets,cut=(kind,addr))
            assert state=='cut' and boot_choice(ipl,partial)=='IPL'
            state,written,changes=replay(ipl,partial,packets)
            assert state=='complete' and written==after and all(a!=IPL_PAGE for _,a,_ in changes)
    print('Forward, rollback or stock, 9 simulated interruptions and retries passed.')


def restore_test(app,ipl,factory,target,*,initial=None):
    from contextlib import contextmanager
    chip=OfflineSectorNOR(target if initial is None else initial,master=False,autocal=True)
    pipe,control,poll=fixture(app,ipl,factory,target,compile_provisioning(autocal=True),chip,autocal=True)
    for at,n in ((0x400fe1d0,0xfffffffe),(0x400fe200,0xffffffff),(0x400fe400,0xffffffff)):
        pipe.cpu.mem_write(at,n.to_bytes(4,'little'))
    assert control(0xc0,0xe7,0,0x3300,12) is None
    @contextmanager
    def connect():
        class Device:
            pass
        dev=Device()
        dev.control=control
        yield dev
    changes=[]
    def writer(path,restore):
        assert restore and path==STOCK and chip.data==factory
        changes.append(path)
    assert workflow(load(ROOT/'固件交付/KDP8-R3',restore=True),restore=True,connect=connect,
                    prompt=lambda _:None,writer=writer,wait=poll,reader=lambda *_:bytes(chip.data))>0
    assert changes==[STOCK] and chip.data==factory
    print('A+B verified MCU, simulated NOR restored before original IPL writer. NOR readback uses memory fixture.')


def main():
    parser=ArgumentParser()
    parser.add_argument('capture',nargs=2,type=Path)
    for name in ('sim','assembler','objcopy'):
        parser.add_argument('--'+name,required=True)
    versions=parser.add_mutually_exclusive_group()
    versions.add_argument('--r4',action='store_true')
    versions.add_argument('--r5',action='store_true')
    versions.add_argument('--r6',action='store_true')
    versions.add_argument('--r7',action='store_true')
    versions.add_argument('--r8',action='store_true')
    versions.add_argument('--r9',action='store_true')
    args=parser.parse_args()
    pre_master=args.r8 or args.r9
    abort_ready=args.r7 or pre_master
    if args.r4 or args.r5 or args.r6 or abort_ready:
        if args.r9:
            from build_r9 import build as link
            from r9_install import APP_SHA,SPI_SHA
        elif args.r8:
            from build_r8 import build as link
            from r8_install import APP_SHA,SPI_SHA
        elif args.r7:
            from build_r7 import build as link
            from r7_install import APP_SHA,SPI_SHA
        elif args.r6:
            from build_r6 import build as link
            from r6_install import APP_SHA,SPI_SHA
        elif args.r5:
            from build_r5 import build as link
            from r5_install import APP_SHA,SPI_SHA
        else:
            from build_r4 import build as link
            from r4_install import APP_SHA,SPI_SHA
        with TemporaryDirectory() as tmp:
            vsb,target,stage,boot,*extra_build=link(lambda src:assemble(src,args.assembler,args.objcopy,Path(tmp)))
        assert sha256(vsb).hexdigest()==APP_SHA and sha256(target).hexdigest()==SPI_SHA
    else:
        vsb,target,stage,boot=build()
        assert sha256(vsb).hexdigest()==MONITOR_SHA
    app,stock,ipl=vsb[256:],STOCK.read_bytes()[256:],read_boot(ARCHIVE)
    boot_test(ipl,app,r4=args.r4,r5=args.r5,r6=args.r6,r7=args.r7,r8=args.r8,r9=args.r9)
    test_key_precedence(stock,app,boot)
    test_update_entry(stock,app)
    test_mode_callers(stock,app)
    check_mode_initialization(stock,app,boot=ipl)
    test_controller_support(stock,app,standalone_chord(stock),ipl=ipl)
    check_maps(stock,app)
    check_panel_masks(stock,app)
    factory=DUMP.read_bytes()
    if not args.r9:
        restore_test(app,ipl,factory,target)
    usb(delay=AUTO_DELAY,combined=app,abort_ready=abort_ready)
    captures=tuple(read_record(p) for p in args.capture)
    check_captured_wiring(captures)
    with TemporaryDirectory() as tmp:
        def asm(text):
            return assemble(text,args.assembler,args.objcopy,Path(tmp))
        if args.r9:
            from check_r9_dsp_probe import REGIONS
            dsp=target[:0x80000]+factory[0x80000:0x81000]+target[0x81000:]
            sizes=dict((*REGIONS,*extra_build[0].items()))
        else:
            dsp,sizes=resident_image(factory,asm,rearm=True,autocal=True,
                                     diagnostics=args.r4 or args.r5 or args.r6 or abort_ready,
                                     cross_return=args.r5 or args.r6 or abort_ready,probe=args.r6,
                                     release_framer=abort_ready,pre_master=pre_master)
        assert test(ARCHIVE,dsp,delay=AUTO_DELAY,combined=app,abort_ready=abort_ready)==(app,target)
        code,extra=source(dsp)
        extra.update({a:extract_region(dsp,2,a,n) for a,n in sizes.items()})
        def case(**kw):
            reports=[]
            def monitor(pipe,i):
                status=pipe.transfer(request(0xc0,0xe7,0,0x3300,4 if args.r9 else 12))
                assert status[:4]==(b'KDR9' if args.r9 else b'KDR8' if args.r8 else b'KDR7' if args.r7 else b'KDR6' if args.r6 else b'KDR5' if args.r5 else b'KDR4' if args.r4 else b'KDR3')
                flags=pipe.transfer(request(0xc0,0xe7,1,0x3300,60))
                assert flags[4]==(0 if i<52 else 2 if i<66 else 3)
                if args.r6 or abort_ready:
                    reports.append(any(pipe.transfer(request(0xc0,0xe7,p,0x3300,32)).strip(b'\0')
                                       for p in (20,21,22)))
                else:
                    reports.append(any(status[8:11]))
            data=wire_test(args,asm,source(factory),(code,extra),captures,(vsb,target,stage),
                           monitor=monitor,**kw)
            assert len(reports)==10 and not any(reports[:5]) and any(reports)==any(data),reports
            return data
        b=case()
        assert b==case(gain=0)
        both=case(active=True)
        assert b!=both and both!=case(active=True,tremolo=False)
        if args.r5 or args.r6 or abort_ready:
            assert case(active=True,a_only=True) not in (b,both)
            assert case(late_a=True)!=b
            assert any(case(active=True,gain=8192))
        if pre_master:
            assert case(active=True,master=0)==case(active=True,master=64)==both
        else:
            assert not any(case(active=True,master=0))
        if abort_ready:
            for shift in (1,2,3):
                assert case(active=True,marker_shift=shift)==both
            assert case(marker_shift=1)==b
    print('Monitor while streaming verified. Real hardware and DSP return timing not tested.')


if __name__=='__main__':
    main()
