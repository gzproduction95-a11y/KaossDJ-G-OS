"""Host protocol for fixed-sector installation. I/O is provided by the caller."""
from dataclasses import dataclass
from hashlib import sha256
from struct import iter_unpack, unpack
from time import monotonic

from recovery_resident_data import AUTOCAL_SECTORS, DUPLEX_SECTORS, MASTER_SECTORS, PROBE_SECTORS
from recovery_session import OUTSIDE_MASTER_SHA, outside_digest, verify_backup

BEGIN, WORD, COMMIT, STATUS = range(0xe8,0xec)
SIZE = 4096
WORDS = SIZE // 4
IDLE, DONE, FAILED = 0, 10, 11


@dataclass(frozen=True)
class Status:
    phase: int
    words: int
    error: int
    sector: int
    restore: int


def read_status(control, *, autocal=False, probe=False, duplex=False):
    reply = control(0xc0,STATUS,0,0,24)
    if duplex:
        magic,sectors=b"KDUX",DUPLEX_SECTORS
    elif probe:
        magic,sectors=b"KDP9",PROBE_SECTORS
    elif autocal:
        magic,sectors=b"KDP8",AUTOCAL_SECTORS
    else:
        magic,sectors=b"KDP7",MASTER_SECTORS
    if reply is None or len(reply) != 24 or reply[:4] != magic:
        raise RuntimeError("未找到组合安装接口")
    state = Status(*unpack("<5I",reply[4:]))
    if (state.phase > FAILED or state.words > WORDS or state.sector >= len(sectors)
            or state.restore > 1 or bool(state.error) != (state.phase == FAILED)):
        raise RuntimeError("安装接口返回的状态无效")
    return state


def plan(current, factory, target, *, restore, target_sha, autocal=False, probe=False):
    """Use addresses from the fixed profile and bytes from a matched bundle."""
    verify_backup(factory)
    if len(current) != len(factory) or len(target) != len(factory) or sha256(target).hexdigest() != target_sha:
        raise ValueError("安装镜像不完整或与清单的校验值不符")
    sectors = PROBE_SECTORS if probe else AUTOCAL_SECTORS if autocal else MASTER_SECTORS
    if autocal or probe:
        unchanged = all(image[a:a+SIZE] == factory[a:a+SIZE]
                        for image in (current,target)
                        for a in range(0,len(factory),SIZE) if a not in sectors)
    else:
        unchanged = all(outside_digest(image,master=True) == OUTSIDE_MASTER_SHA
                        for image in (current,target))
    if not unchanged:
        raise ValueError("有安装范围以外的数据与本机备份不一致")
    output = []
    order = range(len(sectors))
    # Publish the MCU sampler sector last. Invalidate it first when restoring.
    for index in reversed(order) if restore else order:
        address = sectors[index]
        region = slice(address,address+SIZE)
        before, original, updated = current[region], factory[region], target[region]
        desired = original if restore else updated
        if before == desired:
            continue
        if not restore and before != original:
            raise ValueError("存在不完整的外部闪存写入，请先恢复原厂备份")
        output.append((index,desired))
    return output


def provision_sector(control, index, data, *, restore, wait, clock=monotonic, timeout=8,
                     autocal=False, probe=False, duplex=False, progress=None):
    """Stage one sector, resolve a lost ACK from the cursor, then commit once."""
    sectors = DUPLEX_SECTORS if duplex else PROBE_SECTORS if probe else AUTOCAL_SECTORS if autocal else MASTER_SECTORS
    status_options = dict(autocal=autocal, probe=probe, duplex=duplex)
    if not 0 <= index < len(sectors) or len(data) != SIZE:
        raise ValueError("只能提交清单中的完整扇区")
    if control(0x40,BEGIN,index,int(restore),0) != b"":
        raise RuntimeError("设备未接受新的扇区")
    for count,(low,high) in enumerate(iter_unpack("<HH",data),1):
        try:
            reply = control(0x40,WORD,low,high,0)
        except TimeoutError:
            state = read_status(control,**status_options)
            if (state.phase,state.sector,state.restore) != (IDLE,index,int(restore)):
                raise RuntimeError("接收期间设备的扇区状态发生变化")
            if state.words == count:
                reply = b""
            elif state.words == count-1:
                reply = control(0x40,WORD,low,high,0)
            else:
                raise RuntimeError("设备收到的数据位置与安装器不一致")
        if reply != b"":
            raise RuntimeError(f"扇区数据在第 {count} 个字处被拒绝")
        if progress is not None and count % 64 == 0:
            progress(count, WORDS)
    state = read_status(control,**status_options)
    if state != Status(IDLE,WORDS,0,index,int(restore)):
        raise RuntimeError("扇区字节尚未收齐")
    try:
        if control(0x40,COMMIT,0,0,0) != b"":
            raise RuntimeError("设备拒绝写入已接收的扇区")
    except TimeoutError:
        if read_status(control,**status_options).phase == IDLE:
            raise RuntimeError("未确认写入已经启动")
    deadline = clock()+timeout
    while True:
        state = read_status(control,**status_options)
        if (state.words,state.sector,state.restore) != (WORDS,index,int(restore)) or state.phase == IDLE:
            raise RuntimeError("写入期间设备重新启动或更改了扇区")
        if state.phase == FAILED:
            raise RuntimeError(f"第 {index+1} 个扇区校验或写入失败，错误码 {state.error}")
        if state.phase == DONE:
            return
        if clock() >= deadline:
            raise TimeoutError("写入尚未结束，重连后可读取实际存储状态")
        wait()


def install(control, *, read_twice, factory, target, target_sha, restore, wait, clock=monotonic, autocal=False, probe=False):
    """Recheck the whole archive before and after; never issue an IPL write."""
    read_status(control,autocal=autocal,probe=probe)
    changes = plan(read_twice(),factory,target,restore=restore,target_sha=target_sha,autocal=autocal,probe=probe)
    for index,data in changes:
        provision_sector(control,index,data,restore=restore,wait=wait,clock=clock,autocal=autocal,probe=probe)
    expected = factory if restore else target
    if read_twice() != expected:
        raise RuntimeError("安装后的完整存储读回与预期不一致")
    return len(changes)
