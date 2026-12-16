import sys
sys.path.insert(0,'../独立模式联测')
from panel_native import *
from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC,UC_ARM_REG_LR,UC_ARM_REG_R2
cpu=fixture(stock,None)
call(cpu,0x77b8)
cpu.mem_write(CONTROL_ACTIVE,b'\1')
def tx(c,*args):
    print('tx',read(c,c.reg_read(UC_ARM_REG_R0),c.reg_read(UC_ARM_REG_R1)).hex(),hex(c.reg_read(UC_ARM_REG_LR)))
    return_from_boundary(c,*args)
def mem(c,a,ptr,n,v,*args):
    if 0x20000000<=ptr<0x20005000:print('write',hex(c.reg_read(UC_ARM_REG_PC)),hex(ptr),n,hex(v))
def trace(c,a,n,u):
    if a in [0x7780,0x772e,0x775c,0xb50c] or read(c,a,2)[1] in (0xb5,0x47):
        print(hex(a),*[hex(c.reg_read(reg)) for reg in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_LR)])
cpu.hook_add(UC_HOOK_CODE,trace)
cpu.hook_add(UC_HOOK_MEM_WRITE,mem)
for a,f in [(0xc7a2,tx),(0xb50c,return_from_boundary)]:cpu.hook_add(UC_HOOK_CODE,f,begin=a,end=a)
for k in [6,31]:
    cpu.reg_write(UC_ARM_REG_R0,1<<(k%16))
    cpu.reg_write(UC_ARM_REG_R1,k//16)
    call(cpu,0x9fc6)
    call(cpu,0x76d0)
