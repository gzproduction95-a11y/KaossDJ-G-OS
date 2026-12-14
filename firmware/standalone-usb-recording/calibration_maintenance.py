"""Mac USB entry point for the fixed install and restore calibration services."""
from argparse import ArgumentParser
from pathlib import Path
from time import sleep

from read_spi_diagnostic import CHUNK_BYTES, RANGE_BYTES, USBConnection
from recovery_session import install_resident, recover_original, verify_backup

ROOT = Path(__file__).resolve().parents[1]
BACKUP = ROOT/"incoming/KAOSS-DJ_SPI_000000-0EFFFF_c22015.bin"
TRACE_IMAGE = "calibration-spi.bin"
OPCODES = {"install":0xe3, "restore":0xe2}


def calibration_control(exchange, action):
    """Restrict the adapter to full readback, status, and one fixed start opcode."""
    start = (0x40, OPCODES[action], 0, 0, 0)

    def control(kind, code, value, index, length):
        setup = kind, code, value, index, length
        if setup == start:
            return exchange(*setup)
        if kind == 0xc0:
            if setup in ((0xc0,0xa0,0,0,8), (0xc0,0xd7,0,0,32), (0xc0,0xd9,0,0,20),
                         (0xc0,0xd6,0,0,56), (0xc0,0xd6,1,0,44)):
                return exchange(*setup)
            if (code == 0xa1 and 0 <= value <= 65535 and 0 <= index <= 14
                    and 1 <= length <= CHUNK_BYTES and ((index<<16)|value)+length <= RANGE_BYTES):
                return exchange(*setup)
        raise ValueError("该校准操作不允许此 USB 请求")

    return control


def exchange_usb(device, kind, code, value, index, length):
    if kind == 0xc0:
        return device._vendor_in(code,value,index,length,"读取校准维护接口",report_transient=True)
    count = device.lib.libusb_control_transfer(device.handle,kind,code,value,index,None,0,1000)
    if count == -7:
        raise TimeoutError("未收到维护启动回复，正在读取进度")
    if device.check(count,"启动固定的校准维护操作") != 0:
        raise RuntimeError("维护启动回复长度异常")
    return b""


def progress(pass_number, done, total):
    print(f"第 {pass_number} 遍读取外部存储，{done}/{total} 字节", flush=True)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=tuple(OPCODES))
    parser.add_argument("directory",type=Path,help="与固件一同交付的校准目录")
    args = parser.parse_args()
    try:
        original = BACKUP.read_bytes()
        verify_backup(original)
        target = (args.directory/".support"/TRACE_IMAGE).read_bytes() if args.action == "install" else None
        label = "安装校准数据" if args.action == "install" else "还原原厂存储"
        try:
            response = input(f"确认已刷入对应维护固件并按住 A、B 重新插线。按回车开始{label}，Ctrl-C 退出。")
        except (EOFError,KeyboardInterrupt):
            parser.exit(1,"\n已取消。\n")
        if response:
            parser.exit(1,"已取消。\n")
        with USBConnection() as device:
            control = calibration_control(lambda *setup:exchange_usb(device,*setup),args.action)
            options = dict(wait=lambda:sleep(0.02),progress=progress)
            if args.action == "install":
                result = install_resident(control,original,target,**options)
                assert result in ("verified_installed","already_installed")
                print("完整外部存储已核验，下一步可刷入 02 校准取样固件。")
            else:
                result = recover_original(control,original,resident=True,**options)
                assert result in ("verified_original","already_original")
                print("完整外部存储与原厂备份一致，下一步可通过 IPL 恢复原厂 1.06。")
    except (ValueError,OSError,RuntimeError) as error:
        parser.exit(1,f"{error}\n")


if __name__ == "__main__":
    main()
