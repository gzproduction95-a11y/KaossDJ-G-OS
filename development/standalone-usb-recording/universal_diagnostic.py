"""Read KAOSS DJ diagnostic regions over USB without changing device storage."""
from argparse import ArgumentParser
from hashlib import sha256
from json import dumps
from pathlib import Path
from struct import pack, unpack

from boot_preflight import BOOT_BYTES, CHUNK as BOOT_CHUNK, read_board
from read_spi_diagnostic import RANGE_BYTES, USBConnection, read_registers, save_new
from sfdp_preflight import matches_documented_geometry, read_parameters

LIMITS = {"mcu-flash":0x10000, "mcu-sram":0x6000, "spi":RANGE_BYTES}
RAM_BASE = 0x20000000
CHUNK = 60
CAPABILITY = pack("<4sIII",b"KDJ6",1,0x0f,CHUNK)


def detect(control):
    if control(0xc0,0xd7,0,0,len(CAPABILITY)) == CAPABILITY:
        return "KDJ6"
    probe = control(0xc0,0xd6,0,0,56)
    if probe is not None and len(probe) == 56 and probe[:4] == b"KDJ5":
        return "KDJ5"
    probe = control(0xc0,0xa0,0,0,8)
    if probe is not None and len(probe) == 8 and probe[:4] == b"KDJ3":
        return "KDJ3"
    raise ValueError("未找到诊断接口。请在 Standalone 档按住 A、B 插入 USB。")


def summary(control):
    profile = detect(control)
    if profile == "KDJ3":
        registers = read_registers(control)
        return {"profile":profile, "external_flash":{"JEDEC":registers["jedec_id"]},
                "mcu_registers":registers["registers"], "readable_ranges":{"spi":"0x000000–0x0EFFFF"}}
    chip,status,sfdp = read_parameters(control,signature=b"KDJ5")
    cfg,fmpre,fmppe = read_board(control)
    report = {
        "profile":profile,
        "external_flash":{"JEDEC":chip.hex(" "), "status":f"0x{status:02x}", "SFDP":sfdp.hex(),
                          "known_geometry":matches_documented_geometry(chip,sfdp)},
        "mcu_registers":{"BOOTCFG":f"{cfg:#010x}", "FMPRE0":f"{fmpre:#010x}", "FMPPE0":f"{fmppe:#010x}"},
        "readable_ranges":{"mcu-flash":"0x00000000–0x00004FFF，受读取保护限制"},
    }
    if profile == "KDJ6":
        report["mcu_registers"].update(read_registers(control)["registers"])
        report["readable_ranges"] = {"mcu-flash":"0x00000000–0x0000FFFF，受读取保护限制",
            "mcu-sram":"0x20000000–0x20005FFF，诊断态", "spi":"0x000000–0x0EFFFF，外部闪存"}
    return report


def read_kdj5_boot(control, offset, length):
    if offset+length > BOOT_BYTES:
        raise ValueError("KDJ5 只开放 0x0000–0x4FFF 的引导区")
    aligned = offset//BOOT_CHUNK*BOOT_CHUNK
    raw = bytearray()
    for at in range(aligned,offset+length,BOOT_CHUNK):
        part = control(0xc0,0xd2,at//BOOT_CHUNK,0,BOOT_CHUNK)
        if part is None or len(part) != BOOT_CHUNK:
            raise ValueError(f"KDJ5 无法读取引导区地址 {at:#x}")
        raw.extend(part)
    return bytes(raw[offset-aligned:offset-aligned+length])


def read_region(control, space, offset, length):
    limit = LIMITS[space]
    if space == "mcu-sram" and offset >= RAM_BASE:
        offset -= RAM_BASE
    if offset < 0 or length < 1 or offset+length > limit:
        raise ValueError("地址或长度超出所选区域")
    profile = detect(control)
    if profile == "KDJ5" and space == "mcu-flash":
        return read_kdj5_boot(control,offset,length)
    if profile != "KDJ6" and not (profile == "KDJ3" and space == "spi"):
        raise ValueError(f"{profile} 未开放该区域，需要 KDJ6")
    data = bytearray()
    for at in range(offset,offset+length,CHUNK):
        size = min(CHUNK,offset+length-at)
        if space == "spi":
            selector, value, index = 0xa1, at&0xffff, at>>16
        else:
            selector, value, index = 0xd3, at, int(space == "mcu-sram")
        part = control(0xc0,selector,value,index,size)
        if part is None or len(part) != size:
            raise ValueError(f"地址 {at:#x} 读取失败，可能超出允许的读取范围或受到保护")
        data.extend(part)
    return bytes(data)


class DiagnosticConnection(USBConnection):
    def control(self, kind, code, value, index, length):
        if kind != 0xc0 or code not in (0xa0,0xa1,0xd2,0xd3,0xd6,0xd7):
            raise ValueError("此工具仅支持已知的只读诊断请求")
        return self._vendor_in(code,value,index,length,"读取 KDJ6",report_transient=True)


def number(text):
    return int(text,0)


def export(control, space, offset, length, output):
    if output is None and length > 256:
        raise ValueError("超过 256 字节的读取请指定输出文件")
    data = read_region(control,space,offset,length)
    if output is None:
        for i in range(0,len(data),16):
            print(f"{offset+i:08x}  {data[i:i+16].hex(' ')}")
    else:
        save_new(output,data)
        print(f"已保存 {len(data)} 字节到 {output.resolve()}")
        print(f"SHA-256 {sha256(data).hexdigest()}")


def menu(control):
    profile = detect(control)
    items = [("查看芯片和寄存器",None)]
    if profile != "KDJ3":
        items.append(("读取主控闪存","mcu-flash"))
    if profile == "KDJ6":
        items.append(("读取主控诊断态内存","mcu-sram"))
    if profile != "KDJ5":
        items.append(("读取外部闪存","spi"))
    while True:
        print(f"\nKAOSS DJ {profile}")
        for index,(name,_) in enumerate(items,1):
            print(f"{index}. {name}")
        choice = input("输入编号，回车退出。").strip()
        if not choice:
            return
        try:
            index = int(choice)
            if not 1 <= index <= len(items):
                print("请选择列表内的编号。")
                continue
            _, space = items[index-1]
            if space is None:
                print(dumps(summary(control),ensure_ascii=False,indent=2))
            else:
                offset = number(input("起始地址，可输入 0x 开头的十六进制。"))
                length = number(input("读取多少字节？"))
                filename = input("输出文件路径。小范围读取直接回车可在窗口查看。").strip()
                export(control,space,offset,length,Path(filename).expanduser() if filename else None)
        except (ValueError,OSError,RuntimeError) as error:
            print(error)


def main():
    parser = ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode")
    sub.add_parser("summary")
    reading = sub.add_parser("read")
    reading.add_argument("space",choices=tuple(LIMITS))
    reading.add_argument("offset",type=number)
    reading.add_argument("length",type=number)
    reading.add_argument("--output",type=Path)
    args = parser.parse_args()
    try:
        with DiagnosticConnection() as device:
            if args.mode == "summary":
                print(dumps(summary(device.control),ensure_ascii=False,indent=2))
            elif args.mode == "read":
                export(device.control,args.space,args.offset,args.length,args.output)
            else:
                menu(device.control)
    except (EOFError,KeyboardInterrupt):
        return
    except (ValueError,OSError,RuntimeError) as error:
        parser.exit(1,f"{error}\n")


if __name__ == "__main__":
    main()
