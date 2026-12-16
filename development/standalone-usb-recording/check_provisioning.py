"""Exercise the fixed provisioning protocol on native CPU instructions in memory."""
from argparse import ArgumentParser
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from struct import iter_unpack, pack
from tempfile import TemporaryDirectory
from unittest import TestCase
from zlib import crc32

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0

from build_dual_diagnostic import STORAGE_LOOP, build_dual_diagnostic, with_live_stage
from build_provision_diagnostic import CHECKS, GLUE, SETUP, WORKER, build_provision_diagnostic, compile_provisioning
from build_spi_diagnostic import USB_CONFIG, standalone_chord
from build_universal_diagnostic import STOCK
from check_dual_diagnostic import check_ipl_route, prohibit_flash_writes, select, start_live
from check_dsp_background_layout import build_resident_layout
from check_dsp_mix import DUMP, DUMP_SHA
from check_dsp_trace_observer import assemble as blackfin_assemble
from check_dsp_trace_resident import trial_image
from check_early_spi_boot import trace_start
from check_ep0 import enumerate_device, request
from check_integrated import USB_RESET
from check_master_installation import PREFLIGHT_VSB
from check_master_live_capture import COMMAND, FRAMES, SESSION, TRIGGER_FRAME, verify_mcu
from check_master_resident_startup import ROOT, read_boot
from check_recording import read, return_from_boundary
from check_spi_diagnostic import test_controller_support
from check_ssi_tx_measure import adc_samples
from check_stock_sector_restore import submitted
from check_universal_diagnostic import flash_replay
from compact_panel_masks import check_panel_masks
from offline_spi_nor import OfflineSectorNOR, SimulatedPowerLoss
from provision_session import BEGIN, COMMIT, DONE, FAILED, SIZE, STATUS, WORD, install, read_status
from provision_mac import Bundle, TARGET_SHA, VSB_SHA, run_install
from recovery_resident_data import AUTOCAL_SECTORS, DUPLEX_SECTORS, MASTER_SECTORS, PROBE_SECTORS
from same_session_dsp import capture_rows
from universal_diagnostic import read_region


ENTER_LIVE = request(0x40,0xd8)


def make_target(stage, original, assembler, objcopy):
    with TemporaryDirectory(prefix="kaoss-provision-dsp-") as tmp:
        def asm(text):
            return blackfin_assemble(text,assembler,objcopy,Path(tmp))

        observer = trial_image(original,asm,master_trace=True)
        dsp,*_ = build_resident_layout(observer,asm,master_trace=True)
    return with_live_stage(dsp,stage)


def fixture(app, ipl, original, target, kernel, chip, *, autocal=False, probe=False, duplex=False):
    keys = standalone_chord(STOCK.read_bytes()[256:])
    pipe,levels,_,_,_ = trace_start(app,keys,False,STORAGE_LOOP,backend=chip,ipl=ipl,
                                    allow_provision_writes=True)
    assert levels == [0]
    prohibit_flash_writes(pipe.cpu)
    ep0,worker = kernel
    assert read(pipe.cpu,SETUP,len(ep0)) == ep0
    assert read(pipe.cpu,WORKER,len(worker)) == worker
    sectors = DUPLEX_SECTORS if duplex else PROBE_SECTORS if probe else AUTOCAL_SECTORS if autocal else MASTER_SECTORS
    checks = [crc32(image[a:a+SIZE]) for a in sectors for image in (target,original)]
    check_bytes = pack(f"<{len(checks)}I",*checks)
    if autocal or probe or duplex:
        check_bytes += bytes(a >> 12 for a in sectors)
    assert read(pipe.cpu,CHECKS,len(check_bytes)) == check_bytes
    pipe.interrupt(bus_status=USB_RESET)
    assert pipe.transfer(request(0x40,BEGIN,0)) is None
    assert pipe.transfer(request(0xc0,STATUS,length=24)) is None
    enumerate_device(pipe,USB_CONFIG)
    def poll_delay(cpu, *args):
        assert cpu.reg_read(UC_ARM_REG_R0) == 1000
        return_from_boundary(cpu,*args)

    pipe.cpu.hook_add(UC_HOOK_CODE,poll_delay,begin=0xd29c,end=0xd29c)

    def control(*fields):
        return pipe.transfer(request(*fields))

    def wait():
        pipe.cpu.emu_start((GLUE+8)|1,STORAGE_LOOP,timeout=2_000_000,count=600_000)
        assert pipe.cpu.reg_read(UC_ARM_REG_PC) == STORAGE_LOOP

    return pipe,control,wait


def verify(original, target, app, ipl, kernel):
    target_sha = sha256(target).hexdigest()
    assert {i//SIZE*SIZE for i,(a,b) in enumerate(zip(original,target)) if a!=b} == set(MASTER_SECTORS)
    recorded = OfflineSectorNOR(original,master=True)
    pipe,control,wait = fixture(app,ipl,original,target,kernel,recorded)
    sample = MASTER_SECTORS[0]
    assert read_region(control,"spi",sample,47) == original[sample:sample+47]
    assert pipe.transfer(request(0x40,BEGIN,6)) is None
    assert pipe.transfer(request(0x40,WORD,42,12)) is None
    assert pipe.transfer(request(0x40,BEGIN,0,2)) is None
    assert pipe.transfer(request(0x40,BEGIN,0)) == b""
    assert pipe.transfer(request(0x40,COMMIT)) is None
    data = bytearray(target[sample:sample+SIZE])
    data[42] ^= 0x80
    for low,high in iter_unpack("<HH",data):
        assert pipe.transfer(request(0x40,WORD,low,high)) == b""
    assert pipe.transfer(request(0x40,WORD,0,0)) is None
    assert pipe.transfer(request(0x40,COMMIT)) == b""
    assert pipe.transfer(ENTER_LIVE) is None
    assert pipe.transfer(request(0xc0,0xa1,value=0,length=4)) is None
    wait()
    assert read_status(control).phase == FAILED and not submitted(recorded)
    print("Invalid ranges, partial buffers and invalid CRCs never reached erase or program.",flush=True)

    with TestCase().assertRaises(ValueError):
        install(control,read_twice=lambda:original[:-1]+b"\0",factory=original,target=target,
                target_sha=target_sha,restore=False,wait=wait)

    dropped = {WORD:0,COMMIT:0}
    def transient(kind,code,value,index,length):
        reply = control(kind,code,value,index,length)
        if kind == 0x40 and code in dropped and dropped[code] == 0:
            assert reply == b""
            dropped[code] += 1
            raise TimeoutError("modeled lost USB acknowledgement")
        return reply

    def operate(bus, chip, poll, restore):
        return install(bus,read_twice=lambda:bytes(chip.data),factory=original,target=target,
                       target_sha=target_sha,restore=restore,wait=poll)

    assert operate(transient,recorded,wait,False) == 6
    assert recorded.data == target and dropped == {WORD:1,COMMIT:1}
    count = len(submitted(recorded))
    assert operate(control,recorded,wait,False) == 0 and len(submitted(recorded)) == count
    assert operate(control,recorded,wait,True) == 6 and recorded.data == original
    print("Native EP0 and worker installed and restored all six sectors without an intervening MCU flash.",flush=True)

    cut = OfflineSectorNOR(original,master=True,cut_at=2)
    _,connection,poll = fixture(app,ipl,original,target,kernel,cut)
    with TestCase().assertRaises(SimulatedPowerLoss):
        operate(connection,cut,poll,False)
    assert cut.data not in (original,target)
    resumed = OfflineSectorNOR(cut.data,master=True)
    _,connection,poll = fixture(app,ipl,original,target,kernel,resumed)
    with TestCase().assertRaisesRegex(ValueError,"不完整"):
        operate(connection,resumed,poll,False)
    assert not submitted(resumed)
    assert operate(connection,resumed,poll,True) == 1 and resumed.data == original

    interrupted_restore = OfflineSectorNOR(target,master=True,cut_at=1)
    _,connection,poll = fixture(app,ipl,original,target,kernel,interrupted_restore)
    with TestCase().assertRaises(SimulatedPowerLoss):
        operate(connection,interrupted_restore,poll,True)
    assert interrupted_restore.data not in (original,target)
    resumed = OfflineSectorNOR(interrupted_restore.data,master=True)
    _,connection,poll = fixture(app,ipl,original,target,kernel,resumed)
    assert operate(connection,resumed,poll,True) >= 5 and resumed.data == original
    print("Interrupted installation and interrupted recovery both restored through the same A+B interface.",flush=True)


def check_host(original,target,vsb,ipl,kernel):
    """Run the Mac entry point over native EP0, including both complete readbacks."""
    from build_universal_diagnostic import build

    _,boot,code = build()
    old = PREFLIGHT_VSB.read_bytes()[256:]
    app = vsb[256:]
    model = OfflineSectorNOR(original,master=True)
    keys = standalone_chord(STOCK.read_bytes()[256:])
    old_pipe,*_ = trace_start(old,keys,False,boot+code.index(bytes.fromhex("30bf")),backend=model,ipl=ipl)
    old_pipe.interrupt(bus_status=USB_RESET)
    enumerate_device(old_pipe,USB_CONFIG)
    calls = []
    active = old_pipe
    poll = None

    @contextmanager
    def connect():
        pipe = active
        for at,value in ((0x400fe1d0,0xfffffffe),(0x400fe200,0xffffffff),(0x400fe400,0xffffffff)):
            pipe.cpu.mem_write(at,pack("<I",value))
        class Link:
            def control(self,*fields):
                return pipe.transfer(request(*fields))
        yield Link()

    with TemporaryDirectory(prefix="kaoss-provision-host-") as temp:
        bundle = Bundle(Path(temp)/"candidate.vsb",vsb,target,original)

        def program(path):
            nonlocal active,poll
            assert path == bundle.path
            calls.append(path)
            assert len(calls)==1
            active,_,poll = fixture(app,ipl,original,target,kernel,model)

        def wait():
            assert poll is not None
            poll()

        count = run_install(bundle,restore=False,connect=connect,confirm=lambda _:None,run_ipl=program,
                            progress=lambda *_:None,wait=wait)
        assert count == 6 and len(calls)==1 and model.data==target
    print("Mac workflow passed with one IPL invocation and two full native USB readback passes before and after.")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--assembler",required=True)
    parser.add_argument("--objcopy",required=True)
    parser.add_argument("--sim",help="also verify a full paired audio capture through this exact VSB")
    parser.add_argument("--host",action="store_true",help="also exercise the Mac workflow and full USB readbacks")
    args = parser.parse_args()
    original = DUMP.read_bytes()
    assert sha256(original).hexdigest() == DUMP_SHA
    _,stage,*_ = build_dual_diagnostic()
    profiles = compile_provisioning()
    target = make_target(stage,original,args.assembler,args.objcopy)
    ipl = read_boot(ROOT/"incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip")
    vsb,linked_stage,banks = build_provision_diagnostic(original,target,ipl)
    assert linked_stage == stage
    assert sha256(vsb).hexdigest() == VSB_SHA and sha256(target).hexdigest() == TARGET_SHA
    app,stock = vsb[256:],STOCK.read_bytes()[256:]
    flash_replay(ipl,PREFLIGHT_VSB.read_bytes()[256:],app)
    test_controller_support(stock,app,standalone_chord(stock),ipl=ipl)
    check_panel_masks(stock,app)
    print(f"Complete image {len(vsb)} bytes, {sum(b-a for a,b in banks)} spare installer bytes.",flush=True)
    print("MCU",sha256(vsb).hexdigest(),"external",sha256(target).hexdigest(),flush=True)
    verify(original,target,app,ipl,profiles)
    cookie = select(app,standalone_chord(stock),target,STORAGE_LOOP,stage,usable=True,ipl=ipl)
    check_ipl_route(ipl,app,cookie)
    live = start_live(app,target,cookie,stage,ipl=ipl)
    if args.sim:
        rows = [tuple(sample<<8 for sample in adc_samples(i)+adc_samples(i+500))
                for i in range(TRIGGER_FRAME+FRAMES)]
        trace = capture_rows(rows,SESSION,resident_trigger=(TRIGGER_FRAME,COMMAND),master_trace=True,
                             mcu_stage=stage,knob_change=(TRIGGER_FRAME+160,0),sim=args.sim,
                             assembler=args.assembler,objcopy=args.objcopy)
        assert trace.combined_nor == target
        verify_mcu(stock,app,trace,route_master=True,pipe=live)
    if args.host:
        check_host(original,target,vsb,ipl,profiles)


if __name__ == "__main__":
    main()
