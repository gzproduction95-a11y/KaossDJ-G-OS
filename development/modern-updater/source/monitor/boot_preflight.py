"""Read the KAOSS DJ boot area and storage parameters with the fixed KDJ5 diagnostic."""
from argparse import ArgumentParser
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from struct import unpack
from zipfile import ZIP_DEFLATED, ZipFile

from read_spi_diagnostic import USBConnection, save_new
from sfdp_preflight import matches_documented_geometry, read_parameters

BOOT_BYTES = 0x5000
CHUNK = 32
READ_MASK = (1 << (BOOT_BYTES//2048))-1


class BootPreflightConnection(USBConnection):
    def control(self, kind, code, value, index, length):
        geometry = code == 0xd6 and (value,length) in ((0,56),(1,44))
        snapshot = code == 0xd2 and ((value,length) == (0,12)
                                     or 0 <= value < BOOT_BYTES//CHUNK and length == CHUNK)
        if kind != 0xc0 or index != 0 or not (geometry or snapshot):
            raise ValueError("仅支持 KDJ5 存储参数和引导区只读请求")
        return self._vendor_in(code,value,index,length,"读取 KDJ5 预检",report_transient=True)


def read_board(control):
    reply = control(0xc0,0xd2,0,0,12)
    if reply is None or len(reply) != 12:
        raise ValueError("未收到完整的引导配置快照")
    return unpack("<3I",reply)


def read_boot(control):
    image = bytearray()
    for index in range(BOOT_BYTES//CHUNK):
        chunk = control(0xc0,0xd2,index,0,CHUNK)
        if chunk is None or len(chunk) != CHUNK:
            raise ValueError(f"未能读取引导区地址 {index*CHUNK:#06x}")
        image.extend(chunk)
    return bytes(image)


def collect_preflight(control):
    spi = read_parameters(control,signature=b"KDJ5")
    identity,status,parameters = spi
    board = read_board(control)
    bootcfg,fmpre,fmppe = board
    info = {
        "reader":"KDJ5",
        "external_flash":{
            "jedec_id":identity.hex(" "),
            "status":f"0x{status:02x}",
            "sfdp":parameters.hex(),
            "known_geometry":matches_documented_geometry(identity,parameters),
        },
        "mcu":{
            "bootcfg":f"0x{bootcfg:08x}",
            "fmpre0":f"0x{fmpre:08x}",
            "fmppe0":f"0x{fmppe:08x}",
            "rom_boot_gpio_enabled":not bool(bootcfg & 0x100),
            "boot_data_read_enabled":(fmpre & READ_MASK)==READ_MASK,
        },
    }
    if info["mcu"]["rom_boot_gpio_enabled"]:
        port = chr(ord("A")+((bootcfg>>13)&7))
        info["mcu"]["rom_boot_gpio"] = f"P{port}{(bootcfg>>10)&7}"
        info["mcu"]["rom_boot_gpio_active_high"] = bool(bootcfg&0x200)
    image = None
    if info["mcu"]["boot_data_read_enabled"]:
        image = read_boot(control)
        if read_board(control) != board:
            raise ValueError("读取期间主控配置变化")
        if read_boot(control) != image:
            raise ValueError("两次引导区读取不同")
        stack,vector = unpack("<II",image[:8])
        reset = vector & ~1
        info["mcu"]["boot"] = {
            "bytes":len(image),
            "sha256":sha256(image).hexdigest(),
            "reads_match":True,
            "initial_stack":f"0x{stack:08x}",
            "reset_vector":f"0x{vector:08x}",
            "boot_vector_plausible":(0x20000000 < stack <= 0x20006000 and stack%4 == 0
                                    and vector&1 == 1 and 8 <= reset < BOOT_BYTES
                                    and image[reset:reset+2] not in (b"\0\0",b"\xff\xff")),
        }
    if read_board(control) != board or read_parameters(control,signature=b"KDJ5") != spi:
        raise ValueError("复核时芯片身份、状态或配置变化")
    return info,image


def archive_preflight(control):
    info,image = collect_preflight(control)
    out = BytesIO()
    with ZipFile(out,"w",compression=ZIP_DEFLATED) as archive:
        archive.writestr("preflight.json",json.dumps(info,ensure_ascii=False,indent=2))
        if image is not None:
            archive.writestr("mcu-boot.bin",image)
    return out.getvalue(),info


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path,help="新建 ZIP 文件，保存本机只读预检结果")
    args = parser.parse_args()
    try:
        if args.output.exists() or args.output.suffix.lower() != ".zip":
            raise ValueError("请选择尚不存在的 ZIP 文件")
        with BootPreflightConnection() as device:
            archive,info = archive_preflight(device.control)
        save_new(args.output,archive)
        print(json.dumps(info,ensure_ascii=False,indent=2))
    except (ValueError,OSError,RuntimeError) as error:
        parser.exit(1,f"{error}\n")


if __name__ == "__main__":
    main()
