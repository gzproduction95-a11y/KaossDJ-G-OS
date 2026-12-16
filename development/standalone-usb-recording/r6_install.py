"""R5 → R6 only. Run manually in A+B after the signed GUI update."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from subprocess import run
from time import sleep
from master_mac import (ROOT, TOOL, STOCK, STOCK_SHA, Connection, checked, old)
from r5_install import BIN as TARGET, SPI_SHA as TARGET_SHA
from provision_session import read_status, provision_sector
from recovery_resident_data import AUTOCAL_SECTORS
from recovery_session import verify_backup,read_twice
from universal_diagnostic import read_region

APP_SHA='c93bb4b8aba4e5e6742d2e1747fad43cb44f47111b7c7804defeb3d19031aa4c'
SPI_SHA='5fe34e926e46d46d3c71e81541d601bbc25f88de612b228146c4ebab9fe3a493'
VSB='KaossDJ_1.06_KDP8_R6_Probe_TEST.vsb'
BIN='KDP8_R6_DSP.bin'
CHANGES=(0x12000,0x1a000,0x1f000,0x70000)


def validate(current,factory,old_image,target):
    verify_backup(factory)
    for data,digest in ((old_image,TARGET_SHA),(target,SPI_SHA)):
        if sha256(data).hexdigest()!=digest or len(data)!=len(factory):
            raise ValueError('版本或镜像校验失败。')
    if current not in (old_image,target):
        raise ValueError('当前外部存储不是完整 R5 或 R6。请保留提示，不要继续正常开机。')
    changes=tuple(a for a in range(0,len(factory),4096) if target[a:a+4096]!=old_image[a:a+4096])
    if changes!=CHANGES or not set(changes)<=set(AUTOCAL_SECTORS):
        raise ValueError('升级范围不符。')
    return () if current==target else changes


def update(control,factory,old_image,target,*,reader=read_twice,wait=lambda:sleep(.02)):
    old.verify_unit(control)
    state=read_status(control,autocal=True)
    if state.phase or state.words:
        raise ValueError('请重新按 A+B 进入维护模式。')
    app=read_region(control,'mcu-flash',0x5000,0xb000)
    if sha256(checked(STOCK,STOCK_SHA)[:256]+app).hexdigest()!=APP_SHA:
        raise ValueError('请先在 GUI 刷入本目录的 R6 主控。未开始写入。')
    def progress(n,count,total):
        if count==total:
            print(f'外部存储第 {n} 遍读取完成',flush=True)
    changes=validate(reader(control,progress),factory,old_image,target)
    for address in changes:
        index=AUTOCAL_SECTORS.index(address)
        for restore,image in ((True,factory),(False,target)):
            # The stock-sector precondition is retained on both sides.
            part=image[address:address+4096]
            provision_sector(control,index,part,restore=restore,wait=wait,autocal=True)
            if read_region(control,'spi',address,4096)!=part:
                raise RuntimeError(f'扇区 {address:#x} 的读回不一致。')
        print(f'已核验 {changes.index(address)+1}/{len(changes)} 个扇区。',flush=True)
    if changes and reader(control,progress)!=target:
        raise RuntimeError('完整外部镜像与 R6 不一致。')
    return len(changes)


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    d=parser.parse_args().directory.resolve(strict=True)
    try:
        vsb=d/VSB
        checked(vsb,APP_SHA)
        result=run([str(TOOL),'verify',str(vsb)],capture_output=True,text=True)
        if result.returncode or '固件结构和发布身份核验通过' not in result.stdout:
            raise ValueError('R6 包签名未通过。请保留完整目录。')
        target=checked(d/BIN,SPI_SHA)
        old_image=checked(ROOT/'固件交付/KDP8-R5'/TARGET,TARGET_SHA)
        factory=(ROOT/'incoming/KAOSS-DJ_SPI_000000-0EFFFF_c22015.bin').read_bytes()
        verify_backup(factory)
        input('请确认 GUI 已刷 R6，拨 Standalone，按住 A+B 插回 Mac。准备好按回车，完成前不要断电。')
        with Connection() as dev:
            count=update(dev.control,factory,old_image,target)
        print(f'安装完成。R6 全部核验一致，更新 {count} 个扇区。请拔线，不按键插回。')
    except (RuntimeError,OSError,ValueError,EOFError,KeyboardInterrupt) as exc:
        parser.exit(1,f'未完成。{exc}\n请保留提示。若写入曾经开始，保持供电，先不要正常开机。\n')


if __name__=='__main__':
    main()
