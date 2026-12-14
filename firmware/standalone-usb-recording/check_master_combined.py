"""Run the actual KDP8 host workflow, with simulated USB, NOR, ROM and GPIO."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from struct import pack
from unittest import TestCase

from build_master_combined import build_combined
from build_provision_diagnostic import compile_provisioning
from check_provisioning import OfflineSectorNOR, SimulatedPowerLoss, fixture
from check_master_resident_startup import ROOT, STOCK, AUTO_DELAY, read_boot, test
from check_master_usb_session import main as usb
from check_early_spi_boot import test_key_precedence
from check_integrated import test_update_entry, test_mode_callers, board_ready
from check_mcu_snapshot_layout import check_maps, check_mode_initialization
from compact_panel_masks import check_panel_masks
from master_mac import VSB_SHA, TARGET_SHA, workflow, old
from recovery_session import read_twice

ARCHIVE = ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip'


def first_app():
    from master_mac import FIRST_SHA,checked
    return checked(ROOT/'固件交付/KDP8-Master录音测试版/KaossDJ_1.06_KDP8_Master_USB_48k_TEST.vsb',FIRST_SHA)[256:]


def check_switch(stock,app,ipl):
    from check_ep0 import ControlPipe
    from check_recording import MODE,read
    from check_integrated import BOOT_PINS
    from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP
    first=first_app()
    changes={i+0x5000 for i,(a,b) in enumerate(zip(first,app)) if a!=b}
    assert changes and all(at in (0x500e,0x500f) or 0xff88<=at<0xffd8 for at in changes)
    for body,expected in ((stock,[0,1]),(first,[1,1]),(app,[0,1])):
        modes=[]
        for pins in (0,8):
            pipe=ControlPipe(body,boot=ipl)
            cpu=pipe.cpu
            cpu.mem_write(BOOT_PINS,pack('<I',pins))
            cpu.mem_write(MODE,b'\xa5')
            cpu.reg_write(UC_ARM_REG_SP,0x20005ff8)
            cpu.emu_start(0xcab7,0xcaba,count=50000)
            assert cpu.reg_read(UC_ARM_REG_PC)==0xcaba
            modes.append(read(cpu,MODE,1)[0])
            board_ready(pipe,0 if modes[-1] else 127)
        assert modes==expected
    test_mode_callers(stock,app)
    check_mode_initialization(stock,app,boot=ipl)
    print('Factory [0,1], KDP8 [1,1], R2 [0,1]. Native DSP mode replies matched. Changed bytes:',len(changes))


def validate_build(factory,dsp):
    ipl=read_boot(ARCHIVE)
    vsb,target,stage,boot=build_combined(factory,dsp,ipl)
    assert sha256(vsb).hexdigest()==VSB_SHA and sha256(target).hexdigest()==TARGET_SHA
    stock,app=STOCK.read_bytes()[256:],vsb[256:]
    check_switch(stock,app,ipl)
    test_key_precedence(stock,app,boot)
    test_update_entry(stock,app)
    from check_spi_diagnostic import test_controller_support
    from build_spi_diagnostic import standalone_chord
    test_controller_support(stock,app,standalone_chord(stock),ipl=ipl)
    check_panel_masks(stock,app)
    check_maps(stock,app)
    candidate,external=test(ARCHIVE,dsp,delay=AUTO_DELAY,combined=app)
    assert external==target and candidate==app
    usb(delay=AUTO_DELAY,combined=app)
    return vsb,target,stage


def host_test(factory,dsp,*,full=False):
    ipl=read_boot(ARCHIVE)
    vsb,target,stage,boot=build_combined(factory,dsp,ipl)
    assert sha256(vsb).hexdigest()==VSB_SHA and sha256(target).hexdigest()==TARGET_SHA
    previous=old.Bundle.read(ROOT/'固件交付/通用诊断-一次安装测试')
    bundle=old.Bundle(Path('test.vsb'),vsb,target,factory)
    kernels=[compile_provisioning(autocal=active) for active in (False,True)]
    changes=[]
    def reboot(new,image,cut=None,first=False):
        nonlocal chip,pipe,poll
        chip=OfflineSectorNOR(image,master=not new,autocal=new,cut_at=cut)
        unit=bundle if new else previous
        pipe,control,poll=fixture(first_app() if first else unit.vsb[256:],ipl,factory,unit.target,kernels[new],chip,autocal=new)
        for at,n in ((0x400fe1d0,0xfffffffe),(0x400fe200,0xffffffff),(0x400fe400,0xffffffff)):
            pipe.cpu.mem_write(at,pack('<I',n))
        return control
    chip=pipe=poll=None
    @contextmanager
    def connect():
        from check_ep0 import request
        class Device:
            def control(self,*fields):
                return pipe.transfer(request(*fields))
        yield Device()
    def program(path,restore):
        assert chip.data==factory
        assert path==(old.ROOT/'official/KaossDJ_v0106.vsb' if restore else bundle.path)
        changes.append(restore)
        if not restore:
            reboot(True,factory)
    def execute(restore=False,real_reads=False):
        return workflow(bundle,restore=restore,connect=connect,prompt=lambda _:None,writer=program,
                        wait=lambda:poll(),reader=read_twice if real_reads else lambda *_:bytes(chip.data))
    reboot(True,target,first=True)
    def upgrade(path,restore):
        assert not restore and path==bundle.path and not chip.mutations
        changes.append('R2')
    assert workflow(bundle,connect=connect,prompt=lambda _:None,writer=upgrade,wait=lambda:poll(),
                    reader=read_twice if full else lambda *_:bytes(chip.data))==0
    assert changes==['R2'] and not chip.mutations and chip.data==target
    changes.clear()
    print('KDP8 to R2: one MCU writer invocation, zero external writes.',flush=True)
    reboot(False,previous.target)
    assert execute(real_reads=full)==9 and changes==[False] and chip.data==target
    before=chip.mutations
    assert execute()==0 and before==chip.mutations and changes==[False]
    print('Native KDP7 to KDP8 migration and repeat install passed. One IPL invocation.',flush=True)
    reboot(True,previous.target)
    assert execute()==9 and changes==[False] and chip.data==target
    print('GUI-first migration from the exact KDP7 image completed without another IPL operation.',flush=True)
    reboot(True,target)
    assert execute(True,real_reads=full)==9 and chip.data==factory and changes==[False,True]
    print('External recovery matched the archive before stock IPL invocation.',flush=True)
    for image,restore in ((factory,False),(target,True)):
        reboot(True,image,2)
        with TestCase().assertRaises(SimulatedPowerLoss):
            execute(restore)
        assert chip.data not in (factory,target)
        reboot(True,bytes(chip.data))
        assert execute(True)>0 and chip.data==factory
    print('Both interrupted operations recovered using A+B. Full native USB readback:',full,flush=True)


def wire_test(args, asm, native, candidate, captures, built, *, gain=6001, active=False,
              master=127, tremolo=True, late_a=False, monitor=None, a_only=False, marker_shift=0):
    """Use the linked ARM ISR and both real UART parsers, with a 28-frame return model."""
    from struct import unpack_from
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0
    from check_master_usb_session import Session, command, CONTEXT, word, STATE
    from check_automatic_master import capture_packet, serialized, expected_tag
    from check_master_gain_bridge import decode_tx
    from check_dma_capture import ISR, DMA_BANKS, ssi_words
    from check_recording import read
    from check_dsp_master_block_gate import check, session_frame, SESSION_POLL, SESSION_VERSION
    from check_dsp_master_runtime import banks, fixture as execute, OPTIONS, run_elf

    vsb,target,stage=built
    stock=STOCK.read_bytes()[256:]
    count=120
    delay=28
    # The extra A signal in the zero-gain test exercises a muted fader.
    frames=[(tuple(v>>8 for v in a[2:4]) if active or not gain else (0,0),
             tuple(v>>8 for v in b[2:4])) for a,b in zip(captures[0][0],captures[1][0])][:count*4]
    if a_only:
        assert active and not late_a
        frames=[(a,(0,0)) for a,b in frames]
    if late_a:
        assert not active and gain
        frames[304:]=[(tuple(s>>8 for s in captures[0][0][i][2:4]),frames[i][1])
                      for i in range(304,len(frames))]
    session=Session(stock,vsb[256:],read_boot(ARCHIVE),stage,delay=AUTO_DELAY,external_image=target)
    session.level(gain)
    session.stream(True)
    sent=session.clock() or session.clock()
    cpu,pipe=session.cpu,session.pipe
    seed=word(cpu,CONTEXT)
    assert seed==1 and sent==command(seed,gain,AUTO_DELAY)
    commands=[(0,0xb6,0x70,127)]+[(1,*m) for m in session_frame(seed,gain,AUTO_DELAY)]
    dry,_=banks(delay,count,adc_frames=frames,count=count,constant_gain=gain)
    pre_master=getattr(args,'r8',False) or getattr(args,'r9',False)
    crossed=pre_master or any(getattr(args,v,False) for v in ('r5','r6','r7'))
    first_wire=dry[:]
    if crossed:
        from check_r5_wiring import route_returns
        route_returns(first_wire)
    first=execute(*candidate,None,asm,first_wire,delay,count,3,tremolo,configured=True,installed=True,
                  gate_commands=commands,blocks=count,master=master)
    dry_output=run_elf(args.sim, OPTIONS,first,count*192+400)
    api=word(cpu,0x01000054)
    entry=0x01000700
    cpu.mem_write(api+0x40,pack('<I',entry|1))
    cpu.mem_write(entry,b'\x70\x47')
    if not any(a<=0x4000a000<=b for a,b,_ in cpu.mem_regions()):
        cpu.mem_map(0x4000a000,0x1000)
    def dma(c,*_):
        c.reg_write(UC_ARM_REG_R0,0 if c.reg_read(UC_ARM_REG_R0)==channel else 3)
    cpu.hook_add(UC_HOOK_CODE,dma,begin=entry,end=entry)
    rx=[]
    usb=bytearray()
    expected=bytearray()
    def step(i,a,record=False):
        nonlocal channel
        channel,ra,rb,ta,tb=DMA_BANKS[i%2]
        b=tuple(s for _,pair in frames[i*4:i*4+4] for s in pair)
        cpu.mem_write(STATE+ra,ssi_words(a))
        cpu.mem_write(STATE+rb,ssi_words(b))
        pipe.service(ISR)
        if i:
            decoded=tuple(x>>4 for x in decode_tx(read(cpu,STATE+ta,32)))
            rx.append(decoded)
            assert tuple(x>>4 for x in decode_tx(read(cpu,STATE+tb,32)))==tuple(
                s for _,pair in frames[i*4-4:i*4] for s in pair)
        expected.extend(serialized(a if record else (0,)*8))
        if (i+1)%12==0:
            if monitor is not None:
                monitor(pipe,i)
            usb.extend(capture_packet(pipe))
            assert usb==expected,('USB mismatch',i,next((x for x,(l,r) in enumerate(zip(usb,expected)) if l!=r),None))
    channel=0
    for i in range(52):
        step(i,tuple(s>>8 for s in unpack_from('<16i',dry_output,i*192+128)[::2]))
    if not active:
        for i in range(1,25):
            assert rx[i]==tuple((s>>8)&7 for s in unpack_from('<16i',dry_output,i*192+128)[::2])
            assert all(0<s<=7 for s in rx[i])
    # Return the real first 51 ISR results through the modeled physical link.
    incoming=[(0,0)]*delay+[(l<<8,r<<8) for block in rx for l,r in zip(block[::2],block[1::2])]
    if active:
        # Continue unmodified native dry until the first tagged block arrives.
        for t in range(len(incoming),59*4):
            start=(t//4)*128+64+t%4*16
            incoming.append(tuple(unpack_from('<i',dry,start+ch*8)[0] for ch in (0,1)))
    # 52: first ready response. The seed reaches the DSP seven blocks later.
    # 66: active response. The MCU drains two banks before admitting Master.
    polls=[(i,0xb6,SESSION_POLL,SESSION_VERSION) for i in (41,51,65)]
    marker={i:(expected_tag(gain,seed+max(0,i-72)),0) for i in range(59,count)}
    accepted={i:gain for i in marker}
    routed,replies=check(args.sim,asm,native,candidate,delay,commands+polls,59,marker,accepted,None,
        reconstruct_on_accept=True,adc_frames=frames,blocks=count,constant_gain=gain,pilot_rx=incoming,
        master=master,tremolo=tremolo,cross_return=crossed,marker_shift=marker_shift,pre_master=pre_master)
    if getattr(args,'r4',False) or crossed:
        assert [p[-1] for p in replies] in ([2,3],[66,2,3]),replies
        if len(replies)==3:
            session.link.feed(replies[0],2)
            assert word(cpu,CONTEXT+4)==0
            replies=replies[1:]
    assert [p[-1] for p in replies]==[2,3]
    for i in range(52,count):
        if i in (52,66):
            reply=replies[int(i==66)]
            session.link.feed(reply,2)
            assert word(cpu,CONTEXT+4)==reply[-1]
        first=59+bool(marker_shift)
        a=routed[i-first] if i>=first else tuple(s for pair,_ in frames[4*i:4*i+4] for s in pair)
        step(i,a,i>=68)
        if i>=53:
            assert rx[-1]==expected_tag(gain,seed+max(0,i-66)),(i,rx[-1])
    assert len(usb)==2880 and any(usb)==bool(master or pre_master)
    print('Combined ARM SSI and USB, native DSP replies and Master match, A gain',gain,
          'A active',active,'A joined later',late_a,'Master',master,'tremolo',tremolo,flush=True)
    return bytes(usb)
