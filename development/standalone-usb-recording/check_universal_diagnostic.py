"""Run the KDJ6 package through native startup, USB, read protection and IPL."""
from hashlib import sha256
from struct import pack
from unittest import TestCase

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE

from build_spi_diagnostic import USB_CONFIG, standalone_chord
from build_universal_diagnostic import STOCK, build
from check_dsp_mix import DUMP, DUMP_SHA
from check_early_spi_boot import SERVICE_FLAG, test_key_precedence, trace_start
from check_ep0 import CONFIGURED, enumerate_device, request
from check_integrated import BOOT_PINS, SYSCTL, USB_RESET, test_control_table, test_update_entry
from check_master_installation import PREFLIGHT_VSB
from check_master_resident_startup import ROOT, read_boot
from check_mcu_snapshot_layout import check_maps, check_mode_initialization
from check_readback_ipl_receiver import END, PACKET, START, boot_choice, replay
from check_recording import read
from check_sfdp_preflight import ReadOnlyNOR
from check_spi_diagnostic import model_registers, test_controller_support, test_factory_fallback
from universal_diagnostic import CAPABILITY, RAM_BASE, read_region, summary


def flash_replay(boot, current, target):
    packets = [(at,target[at-START:at-START+PACKET]) for at in range(START,END,PACKET)]
    state, image, writes = replay(boot,current,packets)
    assert state == "complete" and image == target
    assert all(at != 0xc800 for _,at,_ in writes)
    assert boot_choice(boot,image) == "application"
    for event in (writes[0], writes[len(writes)//2], writes[-2]):
        kind,at,_ = event
        state,partial,_ = replay(boot,current,packets,cut=(kind,at))
        assert state == "cut" and boot_choice(boot,partial) == "IPL"
        assert replay(boot,partial,packets)[:2] == ("complete",target)


def check(vsb, boot_address, boot_code):
    stock, body = STOCK.read_bytes()[256:], vsb[256:]
    test_key_precedence(stock,body,boot_address)
    test_factory_fallback(body)
    test_control_table(stock,body)
    check_maps(stock,body)
    check_mode_initialization(stock,body)
    test_controller_support(stock,body,standalone_chord(stock))
    test_update_entry(stock,body)
    boot = read_boot(ROOT/"incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip")
    flash_replay(boot,PREFLIGHT_VSB.read_bytes()[256:],body)
    flash_replay(boot,body,stock)
    dump = DUMP.read_bytes()
    assert sha256(dump).hexdigest() == DUMP_SHA
    chip = ReadOnlyNOR(dump)
    pipe,levels,_,_,transactions = trace_start(body,standalone_chord(stock),False,
        boot_address+boot_code.index(b"\x30\xbf"),backend=chip)
    assert levels == [0] and not transactions
    pipe.cpu.mem_map(0,len(boot))
    pipe.cpu.mem_write(0,boot)
    for addr,value in ((SYSCTL+0x1d0,0xfffffffe),(SYSCTL+0x200,0xffffffff),(SYSCTL+0x400,0xffffffff)):
        pipe.cpu.mem_write(addr,pack("<I",value))
    model_registers(pipe.cpu)
    pipe.interrupt(bus_status=USB_RESET)
    assert pipe.transfer(request(0xc0,0xd7,length=16)) is None
    enumerate_device(pipe,USB_CONFIG)

    def control(*args):
        return pipe.transfer(request(*args))

    assert control(0xc0,0xd7,0,0,16) == CAPABILITY
    report = summary(control)
    assert report["external_flash"]["known_geometry"] and report["mcu_registers"]["BOOTCFG"] == "0xfffffffe"
    current_data = boot+body
    gate = []

    def forbid(_cpu,_kind,address,_size,_value,_context):
        raise AssertionError(f"unexpected nonvolatile write {address:#x}")

    pipe.cpu.hook_add(UC_HOOK_MEM_WRITE,forbid,begin=0,end=0xffff)
    pipe.cpu.hook_add(UC_HOOK_MEM_WRITE,forbid,begin=0x400fd000,end=0x400fffff)
    assert read_region(control,"mcu-flash",0,65) == current_data[:65]
    assert read_region(control,"mcu-flash",0x4fe3,0xf7) == current_data[0x4fe3:0x50da]
    assert read_region(control,"mcu-flash",0xffff,1) == current_data[-1:]
    pattern = bytes(range(180))
    pipe.cpu.mem_write(RAM_BASE+0x2700,pattern)
    assert read_region(control,"mcu-sram",RAM_BASE+0x2700,len(pattern)) == pattern
    assert read_region(control,"spi",0xffdb,157) == dump[0xffdb:0x10078]
    assert read_region(control,"spi",len(dump)-1,1) == dump[-1:]
    assert control(0xc0,0xd2,639,0,32) == boot[-32:]
    for setup in ((0x40,0xd3,0,0,4),(0xc1,0xd3,0,0,4),(0xc0,0xd3,0,2,4),
                  (0xc0,0xd3,0,0,0),(0xc0,0xd3,0,0,61),(0xc0,0xd3,0xffff,0,2),
                  (0xc0,0xd3,0x5fff,1,2),(0xc0,0xd7,0,0,15),(0xc0,0xd7,1,0,16),
                  (0xc0,0xa1,0xffff,14,2),(0xc0,0xa1,0,15,1),(0x40,0xe2,0,0,0)):
        assert control(*setup) is None, setup
    for addr,value in ((SERVICE_FLAG,0),(CONFIGURED,0),(CONFIGURED,2),(BOOT_PINS,8)):
        old = read(pipe.cpu,addr,1)
        pipe.cpu.mem_write(addr,bytes([value]))
        assert control(0xc0,0xd3,0,0,4) is None and control(0xc0,0xa1,0,0,4) is None
        pipe.cpu.mem_write(addr,old)
    pipe.cpu.hook_add(UC_HOOK_MEM_READ,lambda _,_k,a,n,*_r:gate.append((a,n)),begin=0x7ff,end=0x800)
    for bit in (0,1):
        pipe.cpu.mem_write(SYSCTL+0x200,pack("<I",0xffffffff^(1<<bit)))
        assert control(0xc0,0xd3,0x7ff,0,2) is None
    assert not gate
    for space,start,length in (("mcu-flash",-1,1),("spi",0xf0000,1),("mcu-sram",0x5fff,2)):
        with TestCase().assertRaises(ValueError):
            read_region(control,space,start,length)
    assert chip.data == dump and not chip.events and not chip.mutations
    assert {t[0] for t in transactions} == {0x03,0x05,0x5a,0x9f}
    print("KDJ6 returned protected MCU flash, diagnostic SRAM, external flash and the existing fixed registers.")
    print("Ordinary mode and IPL preserved, invalid requests refused, zero nonvolatile writes.")


if __name__ == "__main__":
    check(*build())
