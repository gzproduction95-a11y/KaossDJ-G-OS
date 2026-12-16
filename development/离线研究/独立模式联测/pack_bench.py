"""Run a standalone C algorithm on synthetic Cortex M4 memory, not a device build."""
from aux_wire import send,match
from envlab import HERE
from struct import unpack_from,pack
from pathlib import Path
import random, subprocess,tempfile
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_MCLASS,UC_MODE_THUMB,UC_HOOK_CODE,UC_HOOK_MEM_WRITE
from unicorn.arm_const import (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_LR,
    UC_ARM_REG_SP,UC_ARM_REG_PC,UC_CPU_ARM_CORTEX_M4)
WORK=0x20002b4c
SLOTS=0x2000078c
META=WORK+1876
TEXT=0x10000
STOP=0x11000
TOP=0x20005ff8

def compile_test(lut,table_address=0x30000,*,shared=False):
    with tempfile.TemporaryDirectory() as d:
        obj=Path(d)/'bench.o'
        subprocess.run(['clang','--target=armv7em-none-eabi','-mthumb','-mcpu=cortex-m4','-Os',
            '-ffreestanding','-fno-builtin','-fno-jump-tables','-fno-stack-protector',
            *(['-DSHARED_STATE'] if shared else []),'-Wall','-Wextra','-Werror',f'-DLUT={lut}',f'-DTABLE_TEST={table_address}','-c',str(HERE/'aux_packer.c'),'-o',str(obj)],check=True)
        elf=obj.read_bytes()
    off,=unpack_from('<I',elf,32)
    stride,n,ss=unpack_from('<3H',elf,46)
    secs=[unpack_from('<10I',elf,off+i*stride) for i in range(n)]
    def blob(s):return elf[s[4]:s[4]+s[5]]
    names=blob(secs[ss])
    parts={names[s[0]:].split(b'\0')[0]:blob(s) for s in secs}
    assert not parts.get(b'.rel.text') and not parts.get(b'.rodata')
    return parts[b'.text']

def emulator(lut):
    code=compile_test(lut)
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
    cpu.mem_map(TEXT,8192);cpu.mem_write(TEXT,code)
    cpu.mem_map(0x30000,4096)
    cpu.mem_map(0x20000000,0x6000)
    def crc(x):
        for _ in range(lut):x=(x>>1)^(0xedb88320 if x&1 else 0)
        return x
    table=b''.join(pack('<I',crc(x)) for x in range(1<<lut)) if lut else b''
    cpu.mem_write(0x30000,table)
    return cpu,code,table

def run(lut):
    cpu,code,table=emulator(lut)
    def read(a,n=1):return bytes(cpu.mem_read(a,n))
    low=TOP
    def count(c,a,size,user):
        nonlocal steps,low
        steps+=1
        low=min(low,c.reg_read(UC_ARM_REG_SP))
    hook=cpu.hook_add(UC_HOOK_CODE,count)
    def invoke(seq,expect):
        nonlocal steps
        steps=0
        for k,v in ((UC_ARM_REG_R0,WORK),(UC_ARM_REG_R1,SLOTS),(UC_ARM_REG_R2,seq),
                    (UC_ARM_REG_SP,TOP),(UC_ARM_REG_LR,STOP|1)):cpu.reg_write(k,v)
        before=read(WORK,2048)
        cpu.emu_start(TEXT|1,STOP,count=130000)
        assert cpu.reg_read(UC_ARM_REG_PC)==STOP
        assert cpu.reg_read(UC_ARM_REG_R0)==expect
        if expect:assert read(WORK,2048)==before
        return steps
    rng=random.Random(1216)
    costs=[]
    batch=[]
    publish=[]
    def trace(c,access,addr,size,v,user):
        assert size==1
        batch.append(steps)
    cpu.hook_add(UC_HOOK_MEM_WRITE,trace,begin=META+22,end=META+22)
    for a,n in [(WORK-16,16),(META+23,149+16)]:cpu.mem_write(a,bytes([0xa5])*n)
    invoke(0,2)
    cpu.mem_write(META,bytes([50]));invoke(0,3);cpu.mem_write(META,bytes(1))
    totals=[0,0]
    # Two streams use distinct packet boundaries. Generate the same time series for reference.
    blocks=120
    signals=[bytes(768),b'\xff'*768]+[rng.randbytes(768) for _ in range(blocks)]
    channels=[b''.join(s[i+j:i+j+width] for s in signals for i in range(0,768,16))
              for j,width in ((0,12),(12,4))]
    keep=b''
    for ms in range(blocks+1):
        slot=ms%3
        for j,(base,width,pattern) in enumerate([(SLOTS,12,(47,49,48)),(WORK,4,(49,48,47))]):
            n=pattern[ms%3]
            pos=totals[j]*width
            if j==0:
                assert read(META+slot)==bytes(1)
                cpu.mem_write(base+slot*49*width,channels[j][pos:pos+n*width])
                cpu.mem_write(META+slot,bytes([n]))
            else:
                have=read(META+8)[0]
                assert have+n<=100
                for k in range(n):
                    cpu.mem_write(base+4*((totals[j]+k)%100),channels[j][pos+k*4:pos+k*4+4])
                cpu.mem_write(META+8,bytes([have+n]))
            totals[j]+=n
        if not ms:continue
        seq=(ms-3)&0xffffffff
        ctrl=rng.randbytes(ms%9)
        cpu.mem_write(META+10,ctrl+bytes(8-len(ctrl))+bytes([len(ctrl)]))
        w=read(META+5)[0]
        assert read(META+6)[0]==len(keep)//12
        prior=read(SLOTS,1764); phones=read(WORK,400)
        others={k:read(WORK+400+236*k,236) for k in range(3) if k!=(ms-1)%3}
        batch.clear()
        steps=invoke(seq,0)
        assert len(batch)==12 and read(META+22)==bytes([(ms*48)&255])
        if ms<=5:publish.append(batch.copy())
        if ms<=5:costs.append(steps)
        if ms==5:cpu.hook_del(hook)
        assert all(read(WORK+400+236*k,236)==v for k,v in others.items())
        assert read(SLOTS,1764)==prior and read(WORK,400)==phones
        invoke(seq,1)
        assert read(WORK-16,16)==bytes([0xa5])*16 and read(META+23,165)==bytes([0xa5])*165
        lane=read(WORK+1108,768)*2
        start=(w-len(keep)//12)%64*12
        assert lane[start:start+len(keep)]==keep
        tagged=lane[w*12:w*12+576]
        wire=read(WORK+400+((ms-1)%3)*236,235)
        assert (tagged,wire)==send(seq,signals[ms-1],ctrl)
        assert match(seq,tagged,wire)==(signals[ms-1],ctrl)
        keep=tagged[-192:]
        if ms>=3:
            cpu.mem_write(META+6,bytes([16]))
            invoke(seq,1)  # all three serial owners occupied
            cpu.mem_write(META+19+ms%3,bytes(1))
        cpu.mem_write(META+6,bytes([16]))
    print('EACH4',lut,*map(max,zip(*publish)))
    print('PASS LUT',lut,'code',len(code),'table',len(table),'stack',TOP-low,
          'instructions first five blocks',costs,'packets',blocks,flush=True)
if __name__=='__main__':
    for lut in (0,4,8):run(lut)
