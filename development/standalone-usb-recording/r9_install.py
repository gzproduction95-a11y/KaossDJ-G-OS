"""Install R9 from a verified R7 or R8 image. Run manually in A+B after the signed GUI update."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from subprocess import CalledProcessError, run
from time import sleep
from master_mac import (ROOT, TOOL, STOCK, STOCK_SHA, checked, old, write_ipl)
from r7_install import SPI_SHA as R7_SHA
from r8_install import SPI_SHA as R8_SHA
from provision_session import read_status, provision_sector, install
from recovery_resident_data import PROBE_SECTORS
from recovery_session import verify_backup,read_twice
from universal_diagnostic import read_region

APP_SHA='c68be729b5acfa506b6ea80bcca32475ccf87e94405bce285526e116b8871a00'
SPI_SHA='740aa80453eda01c5671f241616b60ac1e33b6398ce112f9697a5fc7335dc34a'
VSB='KaossDJ_1.06_KDP8_R9_Probe_TEST.vsb'
BIN='KDP8_R9_DSP.bin'
CHANGES={
    R7_SHA: (0x1c000,0x1f000,0x55000,0x70000,0x7f000),
    R8_SHA: (0x1f000,0x55000,0x70000,0x7f000),
}


class Connection(old.ProvisionConnection):
    sector_limit=len(PROBE_SECTORS)


def validate(current,factory,target):
    verify_backup(factory)
    if len(current)!=len(factory) or len(target)!=len(factory) or sha256(target).hexdigest()!=SPI_SHA:
        raise ValueError('版本或镜像校验失败。')
    if current==target:
        return ()
    allowed=CHANGES.get(sha256(current).hexdigest())
    if allowed is None:
        raise ValueError('当前外部存储不是完整 R7、R8 或 R9。未开始写入。')
    changes=tuple(a for a in range(0,len(factory),4096) if target[a:a+4096]!=current[a:a+4096])
    if changes!=allowed or not set(changes)<=set(PROBE_SECTORS):
        raise ValueError('升级范围不符。')
    return changes


def verify_maintenance(control):
    """Run fixed device, archive and maintenance guards before any write."""
    old.verify_unit(control)
    state=read_status(control,probe=True)
    if state.phase or state.words:
        raise ValueError('请重新按 A+B 进入维护模式。')
    app=read_region(control,'mcu-flash',0x5000,0xb000)
    if sha256(checked(STOCK,STOCK_SHA)[:256]+app).hexdigest()!=APP_SHA:
        raise ValueError('请先在 GUI 刷入本目录的 R9 主控。未开始写入。')


def progress(n,count,total):
    if count==total:
        print(f'外部存储第 {n} 遍读取完成',flush=True)


def update(control,factory,target,*,reader=read_twice,wait=lambda:sleep(.02)):
    verify_maintenance(control)
    current=reader(control,progress)
    changes=validate(current,factory,target)
    for number,address in enumerate(changes,1):
        index=PROBE_SECTORS.index(address)
        region=slice(address,address+4096)
        steps=[(False,target)]
        if current[region]!=factory[region]:
            steps.insert(0,(True,factory))
        for restore,image in steps:
            part=image[region]
            provision_sector(control,index,part,restore=restore,wait=wait,probe=True)
            if read_region(control,'spi',address,4096)!=part:
                raise RuntimeError(f'扇区 {address:#x} 的读回不一致。')
        print(f'已核验 {number}/{len(changes)} 个扇区。',flush=True)
    if changes and reader(control,progress)!=target:
        raise RuntimeError('完整外部镜像与 R9 不一致。')
    return len(changes)


def restore_storage(control,factory,*,reader=read_twice,wait=lambda:sleep(.02)):
    verify_maintenance(control)
    verify_backup(factory)
    return install(control,read_twice=lambda:reader(control,progress),factory=factory,
                   target=factory,target_sha=sha256(factory).hexdigest(),restore=True,
                   wait=wait,probe=True)


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    parser.add_argument('--restore',action='store_true')
    args=parser.parse_args()
    d=args.directory.resolve(strict=True)
    try:
        factory=(ROOT/'incoming/KAOSS-DJ_SPI_000000-0EFFFF_c22015.bin').read_bytes()
        verify_backup(factory)
        if args.restore:
            input('请进入 R9 的 A+B 维护模式，看到 USb 后按回车恢复外部存储。')
            with Connection() as dev:
                restore_storage(dev.control,factory)
            input('外部闪存与原厂备份一致。请拔线，进入 IPL 后按回车。')
            write_ipl(STOCK,True)
            print('外部闪存与原厂备份一致，原厂主控包已获设备确认。拔线后正常插回。')
            return
        vsb=d/VSB
        checked(vsb,APP_SHA)
        result=run([str(TOOL),'verify',str(vsb)],capture_output=True,text=True)
        if result.returncode or '固件结构和发布身份核验通过' not in result.stdout:
            raise ValueError('R9 包签名未通过。请保留完整目录。')
        target=checked(d/BIN,SPI_SHA)
        input('请确认 GUI 已刷 R9，拨 Standalone，按住 A+B 插回 Mac。准备好按回车，完成前不要断电。')
        with Connection() as dev:
            count=update(dev.control,factory,target)
        print(f'安装完成。R9 全部核验一致，更新 {count} 个扇区。请拔线，不按键插回。')
    except (RuntimeError,OSError,ValueError,EOFError,KeyboardInterrupt,CalledProcessError) as exc:
        parser.exit(1,f'未完成。{exc}\n请保留提示。若写入曾经开始，保持供电，先不要正常开机。\n')


if __name__=='__main__':
    main()
