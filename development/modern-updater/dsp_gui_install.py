"""Entry point for the signed external DSP installer archive."""

from argparse import ArgumentParser
from functools import partial
from hashlib import sha256
from json import loads
from pathlib import Path
from time import sleep
from zipfile import ZipFile
import sys

from provision_mac import ProvisionConnection, verify_unit
from provision_session import provision_sector, read_status
from recovery_resident_data import AUTOCAL_SECTORS, DUPLEX_SECTORS, PROBE_SECTORS
from recovery_session import BACKUP_SHA, read_twice, verify_backup
from universal_diagnostic import read_region


def verified_file(path, size, digest):
    data = path.read_bytes()
    if len(data) != size or sha256(data).hexdigest() != digest:
        raise ValueError(f'{path.name} 与签名发布不符。')
    return data


def progress_line(fraction, message):
    print(f'KAOSS_PROGRESS\t{fraction:.4f}\t{message}', flush=True)


def read_progress(report, start, end, stage, pass_number, count, total):
    fraction = ((pass_number - 1) * total + count) / (2 * total)
    report(start + (end - start) * fraction,
           f'{stage} · 第 {pass_number}/2 遍 · {count // 1024}/{total // 1024} KiB')


def sector_options(profile):
    if profile == 'duplex':
        return DUPLEX_SECTORS, {'duplex': True}
    if profile == 'probe':
        return PROBE_SECTORS, {'probe': True}
    if profile == 'autocal':
        return AUTOCAL_SECTORS, {'autocal': True}
    raise ValueError('外部闪存协议不受支持。')


def restore_reference(current, sector_bytes, sectors):
    """Recover the pinned reference using only the service's writable sectors."""
    if len(current) != 983040 or len(sector_bytes) != 4096 * len(sectors):
        raise ValueError('原厂参考扇区或设备镜像长度不符。')
    if sha256(current).hexdigest() == BACKUP_SHA:
        return current
    reference = bytearray(current)
    for i, address in enumerate(sectors):
        reference[address:address + 4096] = sector_bytes[i * 4096:(i + 1) * 4096]
    result = bytes(reference)
    verify_backup(result)
    return result


def install(control, vsb, target, factory, allowed, *, profile, start_write,
            restore=False, reader=partial(read_twice, progress_parts=32),
            wait=lambda: sleep(.02), report=lambda *_: None):
    sectors, options = sector_options(profile)
    verify_unit(control)
    report(.02, 'DSP 安装 · 正在核对主控固件')
    state = read_status(control, **options)
    if state.phase or state.words:
        raise ValueError('请重新按 A+B 进入维护模式。')
    if read_region(control, 'mcu-flash', 0x5000, len(vsb) - 256) != vsb[256:]:
        raise ValueError('主控内的固件与所选 VSB 不一致。')
    report(.05, '读取外部闪存 · 第 1/2 遍')
    current = reader(control, partial(read_progress, report, .05, .45, '读取外部闪存'))
    if not restore and current == target:
        return 0
    if callable(factory):
        factory = factory(current)
    if restore:
        target = factory
    if current == target:
        return 0
    before = sha256(current).hexdigest()
    if (not restore and before not in allowed) or len(current) != len(target):
        raise ValueError('当前 DSP 镜像与这套固件的升级起点不符。')
    changes = tuple(a for a in range(0, len(target), 4096) if current[a:a+4096] != target[a:a+4096])
    if not set(changes).issubset(sectors):
        raise ValueError('升级范围超出维护模式支持的扇区。')
    if restore:
        changes = tuple(reversed(changes)) # Invalidate the linked MCU stage first.
    steps = []
    for number, address in enumerate(changes, 1):
        part = slice(address, address + 4096)
        if restore or current[part] != factory[part]:
            steps.append((number, address, True, factory[part]))
        if not restore:
            steps.append((number, address, False, target[part]))
    start_write()
    work = .15 / len(steps)
    for step, (number, address, restore_sector, expected) in enumerate(steps):
        bar = .45 + step * work
        action = '恢复原厂数据' if restore_sector else '写入新数据'
        label = f'扇区 {number}/{len(changes)} · {action}'
        report(bar, label)

        def on_transfer(words, total):
            fraction = bar + work * .8 * words / total
            message = (f'{label} · 已发送 {words*4}/{total*4} 字节' if words != total
                       else f'{label} · 等待设备确认写入')
            report(fraction, message)

        provision_sector(control, sectors.index(address), expected, restore=restore_sector,
                         wait=wait, progress=on_transfer, **options)
        report(bar + work * .9, f'回读校验扇区 {number}/{len(changes)}')
        if read_region(control, 'spi', address, 4096) != expected:
            raise RuntimeError(f'扇区 {address:#x} 的读回不一致。')
    report(.60, '最终校验 · 第 1/2 遍')
    if reader(control, partial(read_progress, report, .60, .99, '最终校验')) != target:
        raise RuntimeError('完整 DSP 读回与目标镜像不一致。')
    return len(changes)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('check', 'install', 'restore'))
    parser.add_argument('vsb', type=Path)
    parser.add_argument('bin', type=Path)
    args = parser.parse_args()
    writing = False

    def start_write():
        nonlocal writing
        writing = True

    try:
        with ZipFile(sys.argv[0]) as archive:
            config = loads(archive.read('release-inputs.json'))
            profile = config['profile']
            if 'factory-sectors.binpart' in archive.namelist():
                sectors, _ = sector_options(profile)
                references = archive.read('factory-sectors.binpart')
                if len(references) != len(sectors) * 4096:
                    raise ValueError('原厂参考扇区长度不符。')
                factory = partial(restore_reference, sector_bytes=references, sectors=sectors)
            else:
                factory = archive.read('factory.spi')
                verify_backup(factory)
        vsb = verified_file(args.vsb, 45312, config['vsb'])
        target = verified_file(args.bin, 983040, config['bin'])
        if args.action == 'check':
            ProvisionConnection()  # Resolve local libusb without opening a device.
            print('VSB、DSP 镜像、原厂参考数据与本机 USB 支持检查通过。')
            return
        connection = ProvisionConnection()
        connection.sector_limit = len(sector_options(profile)[0])
        progress_line(0, 'DSP 安装 · 正在检查 USB 维护模式')
        with connection as device:
            restore = args.action == 'restore'
            count = install(device.control, vsb, target, factory, config['from'],
                            profile=profile, start_write=start_write, restore=restore, report=progress_line)
        if restore:
            print(f'外部闪存恢复原厂并通过完整读回。更新 {count} 个扇区。下一步进入 IPL 恢复原厂 VSB。')
            return
        print(f'DSP 安装完成，读回验证一致。更新 {count} 个扇区，拔线后直接插回。')
    except (RuntimeError, ValueError, OSError, EOFError, KeyboardInterrupt) as exc:
        parser.exit(3 if writing else 1, f'{exc}\n')


if __name__ == '__main__':
    main()
