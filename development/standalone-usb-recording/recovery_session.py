"""Host-side session for the fixed recovery profile. All I/O is supplied by the caller."""
from hashlib import sha256
from struct import pack, unpack
from time import monotonic

from read_spi_diagnostic import RANGE_BYTES, capture, read_identity
from recovery_resident_data import BACKUP_SHA, MASTER_SECTORS, MASTER_SHA, RESIDENT_SECTORS, RESIDENT_SHA

SECTOR, SIZE = 0x70000, 4096
OUTSIDE_SHA = "167e3c5c9168b79ccb7a1151706ad27b29e9402e3510b76c0221376257541f90"
CAPABILITY = pack("<4sIII", b"KDR1", 1, SECTOR, SIZE)
THREE_SECTORS = (SECTOR, 0x74000, 0x7f000)
CAPABILITY_THREE = pack("<4s5I",b"KDR3",1,SECTOR,SIZE,*THREE_SECTORS[1:])
OUTSIDE_THREE_SHA = "f82504b7bdef95f80aa4c16821ecab899ca8d64016ce5fcccb0c44c1cdd7b6b8"
CAPABILITY_RESIDENT = pack("<4s7I",b"KDR5",1,SECTOR,SIZE,*RESIDENT_SECTORS[:-1])
CAPABILITY_INSTALL = b"KDI5"+CAPABILITY_RESIDENT[4:]
OUTSIDE_RESIDENT_SHA = "0d94cc9b8013ce316e22bcc66d2404adbf87f94ef587611427d602f8819a8661"
CAPABILITY_MASTER = pack("<4s8I",b"KDR6",1,SECTOR,SIZE,*MASTER_SECTORS[:4],MASTER_SECTORS[-1])
CAPABILITY_MASTER_INSTALL = b"KDI6"+CAPABILITY_MASTER[4:]
OUTSIDE_MASTER_SHA = "05d6e2012c562ce112d68d66ce3bdd8eed684178f2953eee19457b9375a85608"
EXPECTED_IDENTITY = b"KDJ3", bytes.fromhex("c22015")
IDLE, DONE, FAILED = 0, 10, 11


def profile_sectors(three, resident, master):
    if sum((three, resident, master)) > 1:
        raise ValueError("维修配置只能选择一种")
    if master:
        return MASTER_SECTORS
    if resident:
        return RESIDENT_SECTORS
    return THREE_SECTORS if three else (SECTOR,)


def outside_digest(data, *, three=False, resident=False, master=False):
    digest = sha256()
    view, offset = memoryview(data), 0
    for sector in profile_sectors(three, resident, master):
        digest.update(view[offset:sector])
        offset = sector+SIZE
    digest.update(view[offset:])
    return digest.hexdigest()


def status(control, *, three=False, resident=False, master=False):
    sectors = len(profile_sectors(three, resident, master))
    multi = sectors > 1
    count = 20 if multi else 16
    raw = control(0xc0, 0xd9, 0, 0, count)
    if raw is None or len(raw) != count:
        raise RuntimeError("无法取得维修进度")
    fields = unpack("<5I" if multi else "<4I",raw)
    pending, phase, page, error = fields[:4]
    sector = fields[4] if multi else 0
    if (pending > 1 or phase > FAILED or page >= 16 or sector >= sectors
            or (phase == DONE and sector != sectors-1)):
        raise RuntimeError("收到无效的维修进度")
    if phase == FAILED:
        raise RuntimeError(f"机器已停止恢复（错误 {error}，第 {sector+1} 扇区的第 {page+1} 页）")
    if error:
        raise RuntimeError(f"机器报告恢复异常（错误 {error}）")
    return pending, phase


def verify_backup(reference):
    if len(reference) != RANGE_BYTES or sha256(reference).hexdigest() != BACKUP_SHA:
        raise ValueError("本机原始备份的长度或 SHA-256 不符")


def assert_profile(control, three, resident=False, *, installing=False, master=False):
    profile_sectors(three, resident, master)
    if master:
        expected = CAPABILITY_MASTER_INSTALL if installing else CAPABILITY_MASTER
    else:
        expected = (CAPABILITY_INSTALL if installing else CAPABILITY_RESIDENT if resident
                    else CAPABILITY_THREE if three else CAPABILITY)
    if control(0xc0,0xd7,0,0,len(expected)) != expected:
        raise RuntimeError("此设备没有匹配的固定扇区恢复服务")


def inspect_storage(control, *, three=False, resident=False, installing=False, master=False):
    """Return observations from the dedicated probe. No recovery request is sent."""
    assert_profile(control,three,resident,installing=installing,master=master)
    parts = [control(0xc0, 0xd6, index, 0, count) for index, count in ((0, 56), (1, 44))]
    if any(p is None or len(p) != n for p, n in zip(parts, (56, 44))):
        raise RuntimeError("无法完整读出芯片参数，存储可能正忙")
    if parts[0][:4] != b"KDP1" or parts[0][:8] != parts[1][:8]:
        raise RuntimeError("两段读数的身份或状态不一致")
    return parts[0][4:7], parts[0][7], parts[0][8:] + parts[1][8:]


def read_twice(control, progress, *, progress_parts=4):
    if read_identity(control) != EXPECTED_IDENTITY:
        raise RuntimeError("维修接口或存储芯片身份不符")
    return capture(control, EXPECTED_IDENTITY, progress, progress_parts=progress_parts)


def finish_maintenance(control, pending, phase, opcode, *, wait, timeout, clock, profile):
    if not pending and phase == IDLE:
        try:
            response = control(0x40,opcode,0,0,0)
            if response != b"":
                raise RuntimeError("无法确认启动请求")
        except (RuntimeError,OSError) as error:
            pending, phase = status(control,**profile)
            if not pending and phase == IDLE:
                raise RuntimeError("维修请求未确认，设备仍为空闲") from error
    deadline = clock()+timeout
    while phase != DONE:
        if clock() >= deadline:
            raise TimeoutError("等待维修超时，可重连读取当前状态")
        wait()
        pending,phase = status(control,**profile)
        if not pending and phase == IDLE:
            raise RuntimeError("等待期间设备重新启动，需要重新核对完整备份")


def recover_original(control, reference, *, wait, progress, timeout=8, clock=monotonic,
                     three=False, resident=False, master=False):
    """Run only upon an explicit request. The same exclusive connection owns every transfer.

    wait() yields to the foreground worker or waits one polling interval. A
    lost start acknowledgement can resume via status. Reopening a connection
    begins a new session, which repeats identity and backup verification.
    """
    verify_backup(reference)
    assert_profile(control,three,resident,master=master)
    profile = dict(three=three,resident=resident,master=master)
    pending, phase = status(control,**profile)
    if not pending and phase == IDLE:
        current = read_twice(control, progress)
        expected = OUTSIDE_MASTER_SHA if master else (
            OUTSIDE_RESIDENT_SHA if resident else OUTSIDE_THREE_SHA if three else OUTSIDE_SHA
        )
        if outside_digest(current,**profile) != expected:
            raise ValueError("备份范围内还有不属于本维修程序的扇区发生变化")
        if current == reference:
            return "already_original"
        chip_id, flags, sfdp = inspect_storage(control,**profile)
        if chip_id != EXPECTED_IDENTITY[1] or flags & ~2 or sfdp[:4] != b"SFDP":
            raise RuntimeError("芯片身份、只读状态或几何数据不足以启动恢复")
    opcode = 0xe4 if master else (0xe2 if resident else 0xde if three else 0xd8)
    finish_maintenance(control,pending,phase,opcode,wait=wait,timeout=timeout,clock=clock,profile=profile)
    if read_twice(control, progress) != reference:
        raise RuntimeError("恢复后两遍读回的内容与原始备份不符")
    return "verified_original"


def install_resident(control, reference, target, *, wait, progress, timeout=8, clock=monotonic, master=False):
    """Install only from the verified factory archive through the fixed installer service."""
    verify_backup(reference)
    target_sha = MASTER_SHA if master else RESIDENT_SHA
    if len(target) != RANGE_BYTES or sha256(target).hexdigest() != target_sha:
        raise ValueError("安装目标与已核验的镜像不符")
    profile = {"resident":not master,"master":master}
    assert_profile(control,False,installing=True,**profile)
    pending, phase = status(control,**profile)
    if not pending and phase == IDLE:
        current = read_twice(control,progress)
        if current == target:
            return "already_installed"
        if current != reference:
            raise ValueError("安装前两遍读回须与原厂备份一致，部分安装应先恢复原厂")
        chip_id, flags, sfdp = inspect_storage(control,installing=True,**profile)
        if chip_id != EXPECTED_IDENTITY[1] or flags & ~2 or sfdp[:4] != b"SFDP":
            raise RuntimeError("芯片身份、只读状态或几何数据不足以启动安装")
    finish_maintenance(control,pending,phase,0xe5 if master else 0xe3,
                       wait=wait,timeout=timeout,clock=clock,profile=profile)
    if read_twice(control,progress) != target:
        raise RuntimeError("安装后两遍读回须与固定镜像一致")
    return "verified_installed"
