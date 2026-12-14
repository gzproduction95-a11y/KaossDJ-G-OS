"""Run the combined application's USB selection and both startup paths offline."""
from argparse import ArgumentParser
from hashlib import sha256
from json import loads
from struct import pack, unpack, unpack_from
from unittest.mock import patch
from zipfile import ZipFile

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_PRIMASK, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP

from build_dual_diagnostic import (READY, SELECT, STAGE, STATE, STORAGE_LOOP, VALIDATED,
                                   build_dual_diagnostic, with_live_stage)
from build_spi_diagnostic import USB_CONFIG, standalone_chord
from build_universal_diagnostic import STOCK
from check_dsp_mix import DUMP, DUMP_SHA
from check_early_spi_boot import SERVICE_FLAG, trace_start
from check_ep0 import enumerate_device, request
from check_integrated import USB_RESET, USB_RESUME, USB_WAIT, finish_usb_startup, test_update_entry
from check_master_installation import PREFLIGHT_VSB, build_profiles, check_cuts, transfer
from check_master_live_capture import COMMAND, FRAMES, SESSION, TRIGGER_FRAME, verify_mcu
from check_master_resident_startup import ROOT, read_boot
from check_master_stage_loader import STAGE_SECTOR
from check_mcu_snapshot_layout import check_maps, check_mode_initialization
from check_readback_ipl_receiver import machine as ipl_machine
from check_recording import read, return_from_boundary
from check_recovery_profile import check_cold_entry
from check_sfdp_preflight import ReadOnlyNOR
from check_spi_diagnostic import test_controller_support
from check_ssi_tx_measure import adc_samples
from check_universal_diagnostic import flash_replay
from mcu_snapshot import SLOT, SnapshotReader
from offline_spi_nor import OfflineSectorNOR
from same_session_dsp import capture_rows
from universal_diagnostic import CAPABILITY, read_region

ENTER_LIVE = request(0x40,0xd8)
READ_LIVE = request(0xc0,0xd9,length=8)
SELECTED = pack("<II",SELECT ^ 0xffffffff,SELECT)
WATCHDOG, RESC = 0x40000000, 0x400fe05c


def prohibit_flash_writes(cpu):
    def fail(_cpu, _access, address, _size, _value, _data):
        raise AssertionError(f"Unexpected nonvolatile write: {address:#x}")
    cpu.hook_add(UC_HOOK_MEM_WRITE,fail,begin=0,end=0xffff)
    cpu.hook_add(UC_HOOK_MEM_WRITE,fail,begin=0x400fd000,end=0x400fdfff)


def check_ipl_route(boot, app, initial_cookie):
    """Use the archived IPL itself to distinguish watchdog from software reset."""
    for cause, destination in ((0x0a,0xdee0),(0x12,0x22e0)):
        cpu = ipl_machine(boot,app)
        cpu.mem_map(0x40000000,0x100000)
        cpu.mem_map(0xe000e000,0x1000)
        cpu.mem_write(STATE,initial_cookie)
        cpu.mem_write(RESC,pack("<I",cause))
        cpu.mem_write(0x01000a00,bytes.fromhex("00207047"))  # modeled ROM I/O default
        for i, offset in enumerate((0x14,0x18,0x20,0x2c,0x38,0x3c,0x44,0x48,0x54,0x78)):
            table = 0x01000100+0x80*i
            cpu.mem_write(0x01000000+offset,pack("<I",table))
            cpu.mem_write(table,pack("<I",0x01000a01)*32)
            if offset == 0x44:
                cpu.mem_write(table+0x54,pack("<II",0x01000a05,0x01000a09))
        cpu.mem_write(0x01000a04,bytes.fromhex("704700007047"))

        def get_cause(dev, *_):
            dev.reg_write(UC_ARM_REG_R0,unpack("<I",read(dev,RESC,4))[0])

        def clear_cause(dev, *_):
            value, = unpack("<I",read(dev,RESC,4))
            dev.mem_write(RESC,pack("<I",value & ~dev.reg_read(UC_ARM_REG_R0)))

        def spi_version(dev, *args):
            dev.reg_write(UC_ARM_REG_R0,0)
            return_from_boundary(dev,*args)

        cpu.hook_add(UC_HOOK_CODE,get_cause,begin=0x01000a04,end=0x01000a04)
        cpu.hook_add(UC_HOOK_CODE,clear_cause,begin=0x01000a08,end=0x01000a08)
        cpu.hook_add(UC_HOOK_CODE,spi_version,begin=0x18a2,end=0x18a2)
        initial_sp, reset = unpack_from("<II",boot)
        cpu.reg_write(UC_ARM_REG_SP,initial_sp)
        cpu.emu_start(reset,destination,count=240_000)
        assert cpu.reg_read(UC_ARM_REG_PC) == destination, (cause,hex(cpu.reg_read(UC_ARM_REG_PC)))
        assert read(cpu,STATE,len(initial_cookie)) == initial_cookie
    print("The archived IPL started the application after WDT0 reset and entered IPL after software reset.")


def select(app, chord, nor, boot_wait, stage_bytes, *, usable, watchdog_available=True, ipl=None):
    backend = ReadOnlyNOR(nor)
    pipe,levels,_,_,transactions = trace_start(app,chord,False,boot_wait,backend=backend,ipl=ipl)
    assert levels == [0] and not transactions and read(pipe.cpu,READY,4) == bytes(4)
    prohibit_flash_writes(pipe.cpu)
    pipe.interrupt(bus_status=USB_RESET)
    assert pipe.transfer(ENTER_LIVE) is None
    enumerate_device(pipe,USB_CONFIG)
    assert pipe.transfer(request(0xc0,0xd7,length=16)) == CAPABILITY
    assert pipe.transfer(READ_LIVE) is None
    control = lambda *fields: pipe.transfer(request(*fields))
    assert read_region(control,"spi",0x6fff9,18) == nor[0x6fff9:0x7000b]
    assert read_region(control,"mcu-sram",STATE,16) == bytes(16)
    for setup in (request(0xc0,0xd8), request(0x41,0xd8), request(0x40,0xd8,1),
                  request(0x40,0xd8,index=1),request(0x40,0xd8,length=1)):
        assert pipe.transfer(setup) is None
        assert read(pipe.cpu,STATE,16) == bytes(16)
    assert pipe.transfer(ENTER_LIVE) == b""
    assert read(pipe.cpu,STATE,16) == bytes(12)+pack("<I",1)

    cpu = pipe.cpu
    cpu.mem_map(WATCHDOG,0x1000)
    cpu.mem_write(0x400fea00,pack("<I",watchdog_available))
    cpu.mem_write(RESC,pack("<I",0x1a))
    actions = []

    def watchdog(dev, _access, address, size, value, _data):
        assert size == 4
        actions.append((address-WATCHDOG,value))
        if (address-WATCHDOG,value) == (8,3):
            assert dev.reg_read(UC_ARM_REG_PRIMASK) == 1
            assert read(dev,RESC,4) == pack("<I",2)
            assert read(dev,STATE,8) == SELECTED
            dev.emu_stop()       # Model expiration rather than assuming a CPU reset happens here.

    def delay(cpu, *args):
        assert cpu.reg_read(UC_ARM_REG_R0) == 10_000
        return_from_boundary(cpu,*args)

    cpu.hook_add(UC_HOOK_CODE,delay,begin=0xd29c,end=0xd29c)
    cpu.hook_add(UC_HOOK_MEM_WRITE,watchdog,begin=WATCHDOG,end=WATCHDOG+0xfff)
    cpu.emu_start(STORAGE_LOOP|1,0x10000,count=180_000)
    activated = usable and watchdog_available
    assert actions == ([(0xc00,0x1acce551),(12,1),(0,65536),(8,2),(8,3)] if activated else [])
    assert read(cpu,0x400fe600,4) == pack("<I",activated)
    assert transactions[-1] == b"\x03"+STAGE_SECTOR.to_bytes(3,"big")+bytes(len(stage_bytes))
    assert read(cpu,READY,4) == bytes(4)
    assert read(cpu,VALIDATED,4) == pack("<I",usable)
    assert backend.data == nor and not backend.events and not backend.mutations
    cookie = read(cpu,STATE,8)
    assert cookie == (SELECTED if activated else bytes(8))
    if not activated:
        assert pipe.transfer(request(0xc0,0xd7,length=16)) == CAPABILITY
    if not usable:
        assert read(cpu,STAGE,len(stage_bytes)) == bytes(len(stage_bytes))
    return cookie


def start_live(app, nor, cookie, stage, *, keys=0, ipl=None):
    backend = ReadOnlyNOR(nor)
    pipe,levels,_,_,commands = trace_start(app,keys,False,USB_WAIT,backend=backend,
        initial_sram=((STATE,cookie),),spi_events=["PB3 low","SSI3 initialized"],
        initialize_ram=True,reset_cause=0x0a,ipl=ipl)
    assert levels == [0,8]
    assert commands == [b"\x03"+STAGE_SECTOR.to_bytes(3,"big")+bytes(len(stage))]
    assert read(pipe.cpu,STAGE,len(stage)) == stage
    assert read(pipe.cpu,STATE,12) == bytes(8)+pack("<I",1)
    assert read(pipe.cpu,SERVICE_FLAG,1) == bytes(1)
    prohibit_flash_writes(pipe.cpu)
    pipe.interrupt(bus_status=USB_RESET)
    assert pipe.transfer(READ_LIVE) is None
    enumerate_device(pipe,USB_CONFIG)
    assert pipe.transfer(READ_LIVE) == b"KDL1\x01\0\0\0"
    assert pipe.transfer(ENTER_LIVE) is None
    assert pipe.transfer(request(0xc0,0xa1,length=4)) is None
    finish_usb_startup(pipe,host_configured=True)
    cpu = pipe.cpu
    gpio_table, = unpack("<I",read(cpu,0x01000020,4))
    sysctl_table, = unpack("<I",read(cpu,0x01000044,4))
    release_io, delay_io = 0x01000f20, 0x01000f22
    cpu.mem_write(release_io,bytes.fromhex("70477047"))
    cpu.mem_write(gpio_table,pack("<I",release_io|1))
    cpu.mem_write(sysctl_table+0x88,pack("<I",delay_io|1))
    gpio_writes = []

    def pin_write(cpu, *_):
        gpio_writes.append(tuple(cpu.reg_read(reg) for reg in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2)))

    cpu.hook_add(UC_HOOK_CODE,pin_write,begin=release_io,end=release_io)
    cpu.emu_start(USB_RESUME|1,0xca8c,count=6000)
    assert cpu.reg_read(UC_ARM_REG_PC) == 0xca8c
    assert (0x4003d000,4,4) in gpio_writes, gpio_writes  # Factory PJ2 release, after the NOR read.
    cpu.mem_map(0x40008000,0x1000)  # SSI0 and SSI2 apertures used by the modeled DMA ISR.
    cpu.mem_map(0x4000a000,0x1000)
    # Normal ISR owns the slot in this profile. The snapshot wraps that
    # original callback and restores it when the control session closes.
    pipe.cpu.mem_write(SLOT,pack("<I",0x8101))
    snapshot = SnapshotReader(pipe.transfer,dual_receive=True)
    assert snapshot.start(821).committed == 0
    assert snapshot.close(821).committed == 0
    assert read(pipe.cpu,SLOT,4) == pack("<I",0x8101)
    assert backend.data == nor and not backend.events and not backend.mutations
    return pipe


def check_startup(tools=None, *, recovery=False):
    app,stage,boot,code,free = build_dual_diagnostic()
    stock = STOCK.read_bytes()[256:]
    raw = DUMP.read_bytes()
    assert sha256(raw).hexdigest() == DUMP_SHA
    trace = None
    if tools is not None:
        rows = [tuple(s<<8 for s in adc_samples(i)+adc_samples(i+500))
                for i in range(TRIGGER_FRAME+FRAMES)]
        trace = capture_rows(rows,SESSION,resident_trigger=(TRIGGER_FRAME,COMMAND),
                             master_trace=True,mcu_stage=stage,knob_change=(TRIGGER_FRAME+160,0),**tools)
        archived = trace.combined_nor
        modified = {i//4096*4096 for i,(old,new) in enumerate(zip(raw,archived)) if old!=new}
        assert modified == {0x1c000,0x1f000,0x55000,0x6f000,0x70000,STAGE_SECTOR}
    else:
        archived = with_live_stage(raw,stage)
    boot_wait = boot + code.index(bytes.fromhex("30bf"))
    chord = standalone_chord(stock)
    cookie = select(app,chord,archived,boot_wait,stage,usable=True)
    print("KDJ6 accepted the USB mode request, verified the NOR stage and armed a watchdog reset.",flush=True)
    ipl = read_boot(ROOT/"incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip")
    check_ipl_route(ipl,app,cookie)
    check_cold_entry(app,preserved_sram=((STATE,cookie),))
    start_live(app,archived,cookie,stage)
    pipe = start_live(app,archived,cookie,stage,keys=chord)
    damaged = bytearray(archived)
    damaged[STAGE_SECTOR+len(stage)//2] ^= 1
    select(app,chord,bytes(damaged),boot_wait,stage,usable=False)
    select(app,chord,raw,boot_wait,stage,usable=False)
    select(app,chord,archived,boot_wait,stage,usable=True,watchdog_available=False)
    normal_boots = ((False,0,bytes(8),0x02),(False,0,bytes(4)+cookie[4:],0x0a),
                    (False,0,cookie,0x02),(False,0,cookie,0x1a),(True,chord,cookie,0x0a))
    for controller,keys,state,cause in normal_boots:
        end = USB_WAIT if controller else USB_RESUME
        normal,levels,_,_,traffic = trace_start(app,keys,controller,end,
            flash_image=archived,initial_sram=((STATE,state),),reset_cause=cause)
        assert levels == [0,8] and not traffic and read(normal.cpu,STATE,12) == bytes(12)
    check_maps(stock,app)
    check_mode_initialization(stock,app)
    test_controller_support(stock,app,chord)
    test_update_entry(stock,app)
    flash_replay(ipl,PREFLIGHT_VSB.read_bytes()[256:],app)
    flash_replay(ipl,app,stock)
    print(f"One application: {len(stage)} checked RAM code bytes loaded from SPI with {free} internal bytes free.")
    print("Release A+B or keep holding through modeled reset; erased/corrupt stages stay in read mode.")
    if trace is not None:
        verify_mcu(stock,app,trace,route_master=True,pipe=pipe)
        another = start_live(app,archived,cookie,stage)
        verify_mcu(stock,app,trace,route_master=False,pipe=another)
    if recovery:
        check_external_recovery(raw,archived)


def check_external_recovery(original, target):
    archive = ROOT/"incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip"
    with ZipFile(archive) as preflight:
        flash = loads(preflight.read("preflight.json"))["external_flash"]
    assert flash["known_geometry"] and int(flash["status"],16) == 0
    identity, sfdp = bytes.fromhex(flash["jedec_id"]), bytes.fromhex(flash["sfdp"])

    def new_chip(data, **kwargs):
        return OfflineSectorNOR(data,identity=identity,sfdp=sfdp,master=True,**kwargs)

    # Exercise the established maintenance worker with this generated target
    # only inside the test. Release signatures, installers and host allowlists
    # for the previous fixed six-sector profile remain pinned.
    stock = STOCK.read_bytes()
    with patch("recovery_resident_data.MASTER_SHA",sha256(target).hexdigest()):
        installer,rescue = build_profiles(stock,target)
    installed = transfer(stock,installer,original,target,new_chip,installing=True,full_host=False)
    assert installed == target
    assert transfer(stock,rescue,installed,original,new_chip,installing=False,full_host=False) == original
    check_cuts(installer[0],rescue[0],original,target,new_chip,all_cuts=False)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    for name in ("sim","assembler","objcopy"):
        parser.add_argument("--"+name)
    parser.add_argument("--recovery",action="store_true",help="also test simulated external NOR installation and cuts")
    tools = vars(parser.parse_args())
    recovery = tools.pop("recovery")
    if any(tools.values()) and not all(tools.values()):
        parser.error("supply all three Blackfin tools or omit them to check the MCU only")
    if recovery and not all(tools.values()):
        parser.error("--recovery requires the combined MCU/DSP image")
    check_startup(tools if all(tools.values()) else None,recovery=recovery)
