"""KDP7 -> KDP8, or full stock rollback, for the backed-up unit only."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from subprocess import CalledProcessError, run
from time import sleep
import provision_mac as old
from provision_session import STATUS, install, read_status
from recovery_resident_data import AUTOCAL_SECTORS
from recovery_session import read_twice, verify_backup
from universal_diagnostic import read_region

ROOT = old.ROOT
TOOL = ROOT / 'modern-updater/kaoss-dj-updater'
STOCK = ROOT / 'official/KaossDJ_v0106.vsb'
STOCK_SHA = 'a15e48a3926e47bcb90dae2f6b2657a8adde3b102c687e0efabbba115156a2e5'
VSB = 'KaossDJ_1.06_KDP8_R2_Master_USB_48k_TEST.vsb'
TARGET = 'KDP8_Master_48k.bin'
VSB_SHA = 'e849df967dbd0d01e577d1393e962f443dbc03bf56754881c7abe5d26ff55a4d'
MONITOR_SHA = '7289f8332cb4855bd6fa65e4cf6c67d21eb25dfa2002c1de0330051a92bf8b7a'
FIRST_SHA = '7d779f04d2c4ca9da4370a6d72b6775ed07908d8f2feb7bdaaeb063ddcf166a8'
TARGET_SHA = '9b392f76e7b1001a113fd46b9fd712a4a346bb3d9868a25ecb4da77f7e856987'


class Connection(old.ProvisionConnection):
    sector_limit = len(AUTOCAL_SECTORS)


def checked(path, digest):
    data = path.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError(f'{path.name} 校验失败，已停止')
    return data


def load(directory, *, restore=False):
    factory = (ROOT/'incoming/KAOSS-DJ_SPI_000000-0EFFFF_c22015.bin').read_bytes()
    verify_backup(factory)
    checked(STOCK, STOCK_SHA)
    path = directory / VSB
    # A damaged download must never prevent a return to the factory backup.
    if restore:
        return old.Bundle(path,b'',factory,factory)
    if not path.exists() and directory.name == 'KDP8-Master录音测试版':
        raise ValueError('KDP8 初版有档位错误，请使用同级 KDP8-R2 目录里的安装修正版')
    return old.Bundle(path,checked(path,VSB_SHA),checked(directory/TARGET,TARGET_SHA),factory)


def identify(control, *, restore=False):
    old.verify_unit(control)
    reply = control(0xc0,STATUS,0,0,24)
    if not reply or len(reply) != 24 or reply[:4] not in (b'KDP7',b'KDP8'):
        raise ValueError('请拨到 Standalone，按住 A+B 插回 Mac，进入 KDP7 或 KDP8 维护模式')
    new = reply[:4] == b'KDP8'
    state = read_status(control,autocal=new)
    if state.phase not in (0,10) or (state.phase == 0 and state.words):
        raise ValueError('维护进度未清空，请确认没有正在写入的程序，再重新进入 A+B')
    body = read_region(control,'mcu-flash',0x5000,0xb000)
    digest = sha256(STOCK.read_bytes()[:256]+body).hexdigest()
    if new and restore:
        from r4_install import APP_SHA
        from r5_install import APP_SHA as R5_SHA
        from r6_install import APP_SHA as R6_SHA
        from r7_install import APP_SHA as R7_SHA
        from r8_install import APP_SHA as R8_SHA
        if digest in (APP_SHA,R5_SHA,R6_SHA,R7_SHA,R8_SHA):
            return True,False
    if digest not in ((VSB_SHA,FIRST_SHA,MONITOR_SHA) if new else (old.VSB_SHA,)):
        raise ValueError('设备中的主控程序与已验证版本不一致，已停止')
    return new, digest == FIRST_SHA


def write_ipl(path, restore):
    checked(path, STOCK_SHA if restore else VSB_SHA)
    run([str(TOOL),'restore-stock-106' if restore else 'recording-test',str(path)],check=True)


def workflow(bundle, *, restore=False, connect=Connection, prompt=input, writer=write_ipl,
             wait=lambda:sleep(0.02), reader=read_twice):
    def progress(pass_number,count,total):
        if count == total:
            print(f'外部闪存第 {pass_number} 遍读取完成',flush=True)

    def storage(control,new,revert):
        # Recovery needs the verified original only. Host and device both
        # restrict writes to the selected version's fixed sectors.
        image = bundle.factory if revert else bundle.target
        return install(control,read_twice=lambda:reader(control,progress),factory=bundle.factory,
                       target=image,target_sha=sha256(image).hexdigest() if revert else TARGET_SHA,
                       restore=revert,wait=wait,autocal=new)

    with connect() as device:
        new, first = identify(device.control,restore=restore)
        if restore or not new:
            if not restore:
                current = reader(device.control,progress)
                if sha256(current).hexdigest()!=old.TARGET_SHA and current!=bundle.factory:
                    raise ValueError('KDP7 外部闪存不完整，请先运行恢复工具')
            print('先恢复原厂外部闪存。完成前请勿断电。',flush=True)
            count = storage(device.control,new,True)
            print(f'已核对原厂外部闪存，恢复了 {count} 个扇区。', flush=True)
        else:
            # Also support the existing GUI if the MCU VSB was dragged
            # there first. Migrate only the complete, known KDP7 image.
            current = reader(device.control,progress)
            if sha256(current).hexdigest() == old.TARGET_SHA:
                print('已识别 KDP7 诊断数据，正在恢复原厂外部闪存，再安装录音版。',flush=True)
                storage(device.control,True,True)
            if not first:
                return storage(device.control,True,False)
            if current == bundle.target:
                print('KDP8 音频程序两遍核对一致。本次只更新主控，不写外部闪存。',flush=True)
            elif current!=bundle.factory and sha256(current).hexdigest()!=old.TARGET_SHA:
                raise ValueError('外部闪存未能确认，请先恢复原厂备份')
    prompt('请拔线，按住 A+B 和中央 Touch Pad Mode 插回。看到 IPL 后按回车写入主控。')
    writer(STOCK if restore else bundle.path, restore)
    if restore:
        return count
    if first and current == bundle.target:
        return 0
    prompt('主控写入完成。请保持 Standalone，拔线后按住 A+B 插回 Mac。等几秒再回车。')
    with connect() as device:
        if identify(device.control) != (True,False):
            raise ValueError('没有读到新主控，外部闪存未安装')
        return storage(device.control,True,False)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    parser.add_argument('--restore',action='store_true')
    args = parser.parse_args()
    try:
        bundle=load(args.directory.resolve(),restore=args.restore)
        if not args.restore:
            signature=bundle.path.with_name('.'+VSB+'.release.json')
            if not signature.is_file():
                raise ValueError('缺少随固件提供的签名文件，请保留完整目录')
            result=run([str(TOOL),'verify',str(bundle.path)],check=True,capture_output=True,text=True)
            if '固件结构和发布身份核验通过' not in result.stdout:
                raise ValueError('刷机工具未认可录音版签名，已停止')
        action='恢复原厂 1.06' if args.restore else '安装 KDP8 R2 录音测试版'
        input(f'即将{action}。请只接这一台，保持 Standalone，按住 A+B 插回 Mac。准备好后按回车，写入中请勿拔线。')
        n=workflow(bundle,restore=args.restore)
    except (KeyboardInterrupt,EOFError):
        parser.exit(1,'已中止。若写入曾开始，请核对进度，勿直接正常开机。\n')
    except (OSError,RuntimeError,ValueError,CalledProcessError) as exc:
        parser.exit(1,f'未完成。{exc}\n如主控写入中断请保持供电，按说明处理。\n')
    if args.restore:
        print('外部闪存已核对，原厂主控包已获设备确认。拔线后正常插回。')
    else:
        print(f'安装完成，KDP8 外部闪存两遍核对一致，更新了 {n} 个扇区。')
        print('请保持 Standalone，拔线后不按任何键插回，录音选 48 kHz、输入 1/2。')


if __name__ == '__main__':
    main()
