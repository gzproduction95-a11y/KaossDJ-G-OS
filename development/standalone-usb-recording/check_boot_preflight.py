"""Exercise the read-only KDJ5 preflight on the native USB and NOR models."""
from hashlib import sha256
from io import BytesIO
import json
from struct import iter_unpack, pack, pack_into
from unittest import TestCase
from zipfile import ZipFile

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE

from boot_preflight import BOOT_BYTES, CHUNK, READ_MASK, BootPreflightConnection, archive_preflight
from build_spi_diagnostic import (CONFIG_HOOK, FLASH_TEST_HOOK, STANDALONE_FLASH_TEST_OFFSET,
                                  STANDALONE_HOOKS, USB_CONFIG, diagnostic_layout, standalone_chord)
from check_dsp_mix import DUMP, DUMP_SHA
from check_early_spi_boot import SERVICE_FLAG, test_key_precedence, trace_start
from check_ep0 import CONFIGURED, enumerate_device, request
from check_integrated import BOOT_PINS, SYSCTL, USB_RESET, test_control_table, test_update_entry
from check_recording import HERE, VSB_SHA, assemble, read
from check_sfdp_preflight import KDJ3, ReadOnlyNOR
from check_spi_diagnostic import test_controller_support, test_factory_fallback
from firmware_layout import APP_ADDRESS, TABLE_END, thumb_branch

CONFIG_OFFSET = 0x3c
CONFIG_ADDRESS = STANDALONE_HOOKS+0x58
REGISTERS = (SYSCTL+0x1d0,SYSCTL+0x200,SYSCTL+0x400)


def boot_preflight_application(stock_vsb, baseline):
    """Build the body only. Retain the factory app and existing startup mode decisions."""
    if sha256(stock_vsb).hexdigest() != VSB_SHA or sha256(baseline).hexdigest() != KDJ3:
        raise ValueError("unexpected official or KDJ3 input")
    stock = stock_vsb[256:]
    (address,original), (old_boot,boot), (old_config,config), *_ = diagnostic_layout(
        stock,standalone=True,registers=True,early_keys=True)
    handler = assemble("sfdp_preflight_ep0.S",(f"HANDLER_ADDRESS={address:#x}","BOOT_PREFLIGHT"))
    boot_address = address+len(handler)
    assert len(handler)%4 == 0 and boot_address+len(boot) <= TABLE_END
    assert old_boot == address+len(original) and old_config == old_boot+len(boot)
    assert baseline[256+address-APP_ADDRESS:256+old_config-APP_ADDRESS] == original+boot
    hooks = assemble("spi_standalone_hooks.S",(
        "EARLY_SPI_KEYS",f"STANDALONE_SPI_CHORD={standalone_chord(stock):#x}",
        f"STANDALONE_SPI_BOOT={boot_address|1:#x}",
        f"STANDALONE_SPI_PROFILE={CONFIG_ADDRESS:#x}",
        f"STANDALONE_CONFIG_OFFSET={CONFIG_OFFSET:#x}",
    ))
    assert STANDALONE_HOOKS+len(hooks) == CONFIG_ADDRESS
    assert CONFIG_ADDRESS+len(config) <= 0x10000
    app = bytearray(baseline[256:])
    def put(at, data):
        start = at-APP_ADDRESS
        app[start:start+len(data)] = data
    put(address,handler+boot)
    put(STANDALONE_HOOKS,hooks+config)
    put(FLASH_TEST_HOOK,thumb_branch(FLASH_TEST_HOOK,boot_address+STANDALONE_FLASH_TEST_OFFSET))
    put(CONFIG_HOOK,thumb_branch(CONFIG_HOOK,STANDALONE_HOOKS+CONFIG_OFFSET))
    put(0x500e,b"\0\0")
    put(0x500e,pack("<H",-sum(word for word, in iter_unpack("<H",app))&65535))
    assert len(app) == len(stock)
    assert readback_changes(body=app,original=baseline[256:]) <= {0x5000,0x9400,0xa800,0xe800,0xfc00}
    return bytes(app),boot_address,boot


def readback_changes(body, original):
    return {(i+APP_ADDRESS)&~0x3ff for i,(a,b) in enumerate(zip(body,original)) if a!=b}


def check():
    stock = (HERE.parent/"official"/"KaossDJ_v0106.vsb").read_bytes()
    base = (HERE/"KaossDJ_1.06_Standalone_SPI_Early_Registers_OFFLINE.vsb").read_bytes()
    app,boot,code = boot_preflight_application(stock,base)
    factory = stock[256:]
    test_key_precedence(factory,app,boot)
    test_factory_fallback(app)
    test_control_table(factory,app)
    test_controller_support(factory,app,standalone_chord(factory))
    test_update_entry(factory,app)
    saved = DUMP.read_bytes()
    assert sha256(saved).hexdigest() == DUMP_SHA
    chip = ReadOnlyNOR(saved,protected=True)
    pipe, levels, _, _, bus = trace_start(app,standalone_chord(factory),False,
                                          boot+code.index(b"\x30\xbf"),backend=chip)
    assert levels == [0] and not bus
    cpu = pipe.cpu
    cpu.mem_map(0,BOOT_BYTES)
    boot_data = bytearray((n*117+(n>>7))&255 for n in range(BOOT_BYTES))
    pack_into("<II",boot_data,0,0x20005800,0x189)
    cpu.mem_write(0,bytes(boot_data))
    cfg = 0xfffff6fe
    for address,value in zip(REGISTERS,(cfg,0xffffffff,0xfffffc00)):
        cpu.mem_write(address,pack("<I",value))
    cpu.mem_write(0x2000241c,b"HEAD")
    cpu.mem_write(0x2000245c,b"TAIL")
    accesses = []
    def mark_read(_cpu,_kind,address,size,_value,_context):
        assert address+size <= BOOT_BYTES
        accesses.append((address,size))
    def forbid_write(_cpu,_kind,address,_size,_value,_context):
        raise AssertionError(f"write to on-chip flash or flash control at {address:#x}")
    cpu.hook_add(UC_HOOK_MEM_READ,mark_read,begin=0,end=BOOT_BYTES-1)
    cpu.hook_add(UC_HOOK_MEM_WRITE,forbid_write,begin=0,end=0xffff)
    cpu.hook_add(UC_HOOK_MEM_WRITE,forbid_write,begin=0x400fd000,end=0x400fefff)
    pipe.interrupt(bus_status=USB_RESET)
    assert pipe.transfer(request(0xc0,0xd2,length=32)) is None
    enumerate_device(pipe,USB_CONFIG)
    for kind,cmd,value,index,size in (
        (0x40,0xd2,0,0,32),(0xc1,0xd2,0,0,32),(0xc0,0xd2,0,1,32),
        (0xc0,0xd2,640,0,32),(0xc0,0xd2,65535,0,32),(0xc0,0xd2,1,0,12),
        (0xc0,0xd2,0,0,31),(0xc0,0xd2,0,0,64),(0xc0,0xa1,0,0,32),
        (0xc0,0xa0,0,0,8),(0x40,0xe2,0,0,0),(0x40,0xe3,0,0,0),
    ):
        assert pipe.transfer(request(kind,cmd,value,index,size)) is None
    for address,value in ((SERVICE_FLAG,0),(BOOT_PINS,8),(CONFIGURED,0),(CONFIGURED,2)):
        old = read(cpu,address,1)
        cpu.mem_write(address,bytes([value]))
        assert pipe.transfer(request(0xc0,0xd2,length=32)) is None
        cpu.mem_write(address,old)
    assert not accesses and not bus

    class SimulatedConnection(BootPreflightConnection):
        def __init__(self):
            self.requests = []

        def _vendor_in(self, code, value, index, length, operation, *, report_transient=False):
            assert report_transient
            self.requests.append((code,value,index,length))
            return pipe.transfer(request(0xc0,code,value,index,length))

    connection = SimulatedConnection()
    encoded,report = archive_preflight(connection.control)
    assert report["external_flash"]["known_geometry"] and report["external_flash"]["status"] == "0x1c"
    assert report["mcu"]["boot"]["boot_vector_plausible"]
    assert report["mcu"]["rom_boot_gpio_enabled"] and report["mcu"]["rom_boot_gpio"] == "PH5"
    with ZipFile(BytesIO(encoded)) as archive:
        assert json.loads(archive.read("preflight.json")) == report
        assert archive.read("mcu-boot.bin") == boot_data
    chunks = [(0xd2,index,0,CHUNK) for index in range(BOOT_BYTES//CHUNK)]
    assert [t for t in connection.requests if t[0] == 0xd2 and t[3] == CHUNK] == chunks*2
    assert sum(size for _,size in accesses) == 2*BOOT_BYTES
    assert all(code in (0xd2,0xd6) for code, *_ in connection.requests)
    for invalid in ((0x40,0xe3,0,0,0),(0xc0,0xa1,0,0,32),(0xc0,0xd2,640,0,32)):
        with TestCase().assertRaises(ValueError):
            connection.control(*invalid)
    for read_bit in range(10):
        cpu.mem_write(REGISTERS[1],pack("<I",READ_MASK^(1<<read_bit)))
        previous = len(accesses)
        assert pipe.transfer(request(0xc0,0xd2,length=CHUNK)) is None
        assert pipe.transfer(request(0xc0,0xd2,value=639,length=CHUNK)) is None
        assert len(accesses) == previous
    encoded,report = archive_preflight(connection.control)
    assert not report["mcu"]["boot_data_read_enabled"]
    with ZipFile(BytesIO(encoded)) as archive:
        assert archive.namelist() == ["preflight.json"]
    assert read(cpu,0x2000241c,4)==b"HEAD" and read(cpu,0x2000245c,4)==b"TAIL"
    assert read(cpu,0,BOOT_BYTES)==boot_data and read(cpu,APP_ADDRESS,len(app))==app
    assert chip.data == saved and not chip.events and not chip.mutations
    assert {transfer[0] for transfer in bus} == {0x05,0x5a,0x9f}
    print("KDJ5 read 20,480 boot bytes twice, returned all three control registers and obtained SFDP.")
    print("Each unavailable read-protection bit blocked all boot data reads; no write was observed.")
    print(f"Unsigned KDJ5 body SHA256 {sha256(app).hexdigest()}.")


if __name__ == "__main__":
    check()
