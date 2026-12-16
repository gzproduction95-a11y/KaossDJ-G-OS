"""Test compact stereo storage via CPU hooks. Does not alter image instructions."""
from pause_probe import ROOT,RELEASE_VSB,RELEASE_BIN,read_boot,run_pause
from ring_probe import RECORD_STORAGE,RECORD_QUEUE,read,run,STAGE_SECTOR,playback_packet,Session,patch
from pack_bench import compile_test
from unicorn import UC_HOOK_CODE,UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R3
from struct import pack

TAIL=RECORD_STORAGE+1024
# The unused pair is redirected to a test-only scratch area. Reads return zero.
SINK=0x600000
def adapter(cpu,image=None):
    if image is None:cpu.mem_map(SINK,4096)
    guard=image if image is not None else b'\xa5'*1024
    assert len(guard)==1024
    cpu.mem_write(TAIL,guard)
    counts=[0]*4
    def track(c,addr,size,data):
        if c.reg_read(UC_ARM_REG_R0)!=RECORD_QUEUE:return
        if addr in (0x7d6e,0x7de0):
            index=c.reg_read(UC_ARM_REG_R3)-RECORD_STORAGE
            assert 0<=index<2048 and index%16==0
            c.reg_write(UC_ARM_REG_R3,RECORD_STORAGE+index//2)
            counts[addr==0x7de0]+=1
        elif image is not None:
            # Resident experiment drops the second pair without scratch RAM.
            if addr==0x7dec:c.reg_write(UC_ARM_REG_R7,0)
            if addr==0x7df2:c.reg_write(UC_ARM_REG_R3,0)
            if addr in (0x7d7e,0x7dec):counts[2+(addr==0x7dec)]+=1
            c.reg_write(UC_ARM_REG_PC,(addr+size)|1)
        else:
            c.reg_write(UC_ARM_REG_R3,SINK+(16 if addr==0x7dec else 0))
            counts[2+(addr==0x7dec)]+=1
    from unicorn.arm_const import UC_ARM_REG_PC,UC_ARM_REG_R7
    extra=(0x7d8e,0x7df2) if image is not None else ()
    for pc in (0x7d6e,0x7d7e,0x7de0,0x7dec,*extra):
        cpu.hook_add(UC_HOOK_CODE,track,begin=pc,end=pc)
    hits=[]
    from unicorn import UC_MEM_READ
    def trap(c,access,a,n,v,u):
        pc=c.reg_read(UC_ARM_REG_PC)
        if image is not None and access==UC_MEM_READ and TAIL<=pc<TAIL+960:return
        hits.append((pc,a,n))
    cpu.hook_add(UC_HOOK_MEM_WRITE|UC_HOOK_MEM_READ,trap,begin=TAIL,end=TAIL+1023)
    def verify(*,traffic=True):
        assert not hits and read(cpu,TAIL,1024)==guard,hits[:3]
        if traffic:assert min(counts)>0 and counts[:2]==counts[2:]
        assert read(cpu,RECORD_QUEUE+3,1)==b'\x7f'
    return verify

def check():
    folder=ROOT/'固件交付/KDP8-R10.3'
    app=(folder/RELEASE_VSB).read_bytes()
    spi=(folder/RELEASE_BIN).read_bytes()
    boot=read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')
    stage=spi[STAGE_SECTOR:STAGE_SECTOR+3440]
    checks=[]
    def attach(cpu):checks.append(adapter(cpu))
    old=Session.__init__
    def init(session,*args,**kw):
        old(session,*args,**kw)
        attach(session.cpu)
    for duplex,first,digital in [(True,False,True),(True,True,False),(False,False,False)]:
        with patch.object(Session,'__init__',init):
            run(app,spi,stage,boot,playback_packet,duplex=duplex,playback_first=first,digital=digital)
        checks.pop()()
    for miss in range(6):
        ref=run_pause(app,spi,boot,128,miss,lambda c:None)
        got=run_pause(app,spi,boot,128,miss,attach)
        checks.pop()()
        assert ref==got
        print('PASS skipped',miss,'peak',got[0],'first mismatch vs uninterrupted',got[1],'bytes same as original',len(got[2]))
    needed=len(compile_test(4,TAIL+960))+64
    assert needed<=1024
    print('PASS protected upper 1024 bytes',hex(TAIL),'packed algorithm size incl LUT',needed)
if __name__=='__main__':check()
