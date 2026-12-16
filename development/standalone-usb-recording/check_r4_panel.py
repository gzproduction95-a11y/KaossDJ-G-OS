"""Extract internal deck control packets using original 1.06 Standalone dispatch in Unicorn."""
from check_master import (fixture, assemble, call, read, MODE, CONTROL_ACTIVE, GAIN, UC_HOOK_CODE,
                          UC_ARM_REG_R0, UC_ARM_REG_R1, return_from_boundary, VSB_SHA)
from struct import unpack
from pathlib import Path
from hashlib import sha256


def packets():
    vsb = (Path(__file__).resolve().parents[1] / 'official/KaossDJ_v0106.vsb').read_bytes()
    assert sha256(vsb).hexdigest() == VSB_SHA
    cpu = fixture(vsb[256:], assemble())
    call(cpu,0x77b8)
    assert read(cpu,MODE,1) == b'\0'
    cpu.mem_write(CONTROL_ACTIVE,b'\1')
    log = []
    def uart(cpu,address,size,data):
        log.append(read(cpu,cpu.reg_read(UC_ARM_REG_R0),cpu.reg_read(UC_ARM_REG_R1)))
        return_from_boundary(cpu,address,size,data)
    cpu.hook_add(UC_HOOK_CODE,uart,begin=0xc7a2,end=0xc7a2)
    cpu.hook_add(UC_HOOK_CODE,return_from_boundary,begin=0xb50c,end=0xb50c)
    for key in (1,2,0x21,0x23,0x24,0x25,0x26,0x50,0x52,0x53,0x54,0x55):
        for value in (0,127):
            log.clear()
            cpu.reg_write(UC_ARM_REG_R0,key<<8 | value<<24)
            call(cpu,0x7780)
            call(cpu,0x76d0)
            yield key,value,b''.join(log),unpack('<hh',read(cpu,GAIN+2,4))


if __name__=='__main__':
    for key,value,command,gains in packets():
        print(hex(key),value,command.hex(),gains)
