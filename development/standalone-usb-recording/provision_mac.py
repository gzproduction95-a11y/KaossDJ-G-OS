"""Install the fixed combination for the archived KAOSS DJ using one MCU VSB write."""
from argparse import ArgumentParser
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from subprocess import CalledProcessError, run
from time import sleep

from boot_preflight import read_board, read_boot
from provision_session import BEGIN, COMMIT, STATUS, WORD, install, read_status
from read_spi_diagnostic import USBConnection
from recovery_resident_data import MASTER_SECTORS
from recovery_session import EXPECTED_IDENTITY, read_twice, verify_backup
from sfdp_preflight import matches_documented_geometry, read_parameters
from universal_diagnostic import read_region

ROOT = Path(__file__).resolve().parents[1]
IPL_SHA = "cb4dc5bc17fd99c09ddd06ebe5d190160cee07ad9fdb3e306a804c7bd2ed6b00"
VSB_SHA = "ae58413adf7a7f8860478058548e99225cd667d71ec6f73fbc3aa47465104315"
TARGET_SHA = "a0366c5a1b595188214df0ca6e1f0ad47b9a402f6f84ffd6d5489eb5d8184405"
VSB_NAME = "KaossDJ_1.06_KDP7_组合诊断_TEST.vsb"
TARGET_NAME = "KaossDJ_1.06_KDP7_外部闪存.bin"


class ProvisionConnection(USBConnection):
    sector_limit = len(MASTER_SECTORS)

    def control(self,kind,code,value,index,length):
        if kind == 0xc0 and (code in (0xa0,0xa1,0xd2,0xd3,0xd6,0xd7)
                            or (code,value,index,length)==(STATUS,0,0,24)):
            return self._vendor_in(code,value,index,length,"读取安装状态",report_transient=True)
        arm = code == BEGIN and 0 <= value < self.sector_limit and index in (0,1)
        word = code == WORD and 0 <= value <= 65535 and 0 <= index <= 65535
        commit = (code,value,index) == (COMMIT,0,0)
        if (kind,length) != (0x40,0) or not (arm or word or commit):
            raise ValueError("请求不属于固定扇区安装协议")
        result = self.lib.libusb_control_transfer(self.handle,kind,code,value,index,None,0,1000)
        if result == -7:
            raise TimeoutError("设备确认超时")
        if result == -9:
            return None
        self.check(result,"提交外部闪存安装请求")
        return b""


@dataclass(frozen=True)
class Bundle:
    path: Path
    vsb: bytes
    target: bytes
    factory: bytes

    @classmethod
    def read(cls,directory):
        path = directory.resolve()/VSB_NAME
        vsb = path.read_bytes()
        target = (directory/TARGET_NAME).read_bytes()
        factory = (ROOT/"incoming/KAOSS-DJ_SPI_000000-0EFFFF_c22015.bin").read_bytes()
        verify_backup(factory)
        if sha256(vsb).hexdigest() != VSB_SHA or sha256(target).hexdigest() != TARGET_SHA:
            raise ValueError("组合固件或外部闪存文件与核验过的测试版不一致")
        return cls(path,vsb,target,factory)


def verify_unit(control):
    if sha256(read_boot(control)).hexdigest() != IPL_SHA:
        raise ValueError("设备 IPL 与这套固件依赖的原厂备份不一致")
    _,fmpre,_ = read_board(control)
    if fmpre != 0xffffffff:
        raise ValueError("主控的读取保护与这套组合固件的要求不符")
    identity,flags,parameters = read_parameters(control,signature=b"KDJ5")
    if identity != EXPECTED_IDENTITY[1] or flags & ~2 or not matches_documented_geometry(identity,parameters):
        raise ValueError("外部闪存身份、保护状态或页尺寸与已验证的设备不符")


def check_running_app(control,bundle):
    read_status(control)
    if read_region(control,"mcu-flash",0x5000,len(bundle.vsb)-256) != bundle.vsb[256:]:
        raise ValueError("设备运行的应用与选择的组合固件不一致")


def run_install(bundle,*,restore,connect=ProvisionConnection,confirm=input,run_ipl=None,progress=None,
                wait=lambda:sleep(0.02)):
    """Only the transition from the old app may invoke the IPL writer."""
    if run_ipl is None:
        run_ipl = lambda path: run([str(ROOT/"modern-updater/kaoss-dj-updater"),
                                   "spi-diagnostic-test",str(path)],check=True)
    if progress is None:
        def progress(pass_number,count,total):
            if count==total:
                print(f"外部闪存第 {pass_number} 遍读取完成",flush=True)

    with connect() as unit:
        control = unit.control
        verify_unit(control)
        reply = control(0xc0,STATUS,0,0,24)
        provisioned = reply is not None and len(reply)==24 and reply[:4]==b"KDP7"
        if provisioned:
            check_running_app(control,bundle)

    if not provisioned:
        if restore:
            raise ValueError("请用已经刷入的组合固件进入 A+B 诊断，再恢复外部闪存")
        print("已确认这台 KAOSS DJ 的 IPL 与备份一致。")
        confirm("按住 A、B 和中央 Touch Pad Mode 插 USB，看到 IPL 后回车。")
        run_ipl(bundle.path)
        confirm("把拨杆放在 Standalone，拔线后按住 A+B 插回，等 Mac 识别后回车。")

    with connect() as unit:
        control = unit.control
        check_running_app(control,bundle)
        return install(control,read_twice=lambda:read_twice(control,progress),factory=bundle.factory,
                       target=bundle.target,target_sha=TARGET_SHA,restore=restore,wait=wait)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path,help="已核验的组合固件目录")
    parser.add_argument("--restore-spi",action="store_true",help="只恢复 DSP 外部闪存")
    args = parser.parse_args()
    try:
        bundle = Bundle.read(args.directory)
        count = run_install(bundle,restore=args.restore_spi)
    except (EOFError,KeyboardInterrupt):
        parser.exit(1,"安装已停止。重新进入 A+B 可读取或恢复外部闪存。\n")
    except (RuntimeError,OSError,ValueError,CalledProcessError) as error:
        parser.exit(1,f"{error}\n")
    action = "恢复" if args.restore_spi else "安装"
    print(f"{action}完成。外部闪存两遍读回一致，更新了 {count} 个扇区。")


if __name__ == "__main__":
    main()
