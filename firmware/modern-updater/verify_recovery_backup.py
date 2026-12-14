"""Verify two TM4C1233D5PZ flash reads against the known KAOSS DJ 1.06 application."""

import argparse
from hashlib import sha256
from pathlib import Path
from struct import unpack_from

FLASH_SIZE = 0x10000
APP_START = 0x5000
SRAM_START = 0x20000000
SRAM_TOP = 0x20006000
VSB_HEADER = 0x100
STOCK_VSB_SHA = "a15e48a3926e47bcb90dae2f6b2657a8adde3b102c687e0efabbba115156a2e5"


def verify(first, second, stock_vsb):
    if sha256(stock_vsb).hexdigest() != STOCK_VSB_SHA:
        raise ValueError("原厂 1.06 VSB 的 SHA-256 不符。")
    if len(first) != FLASH_SIZE or len(second) != FLASH_SIZE:
        raise ValueError("两份转储都必须覆盖片上 Flash 全部 64 KiB。")
    if first != second:
        raise ValueError("两份完整转储的字节不同。")
    stack, vector = unpack_from("<II", first)
    if not (SRAM_START < stack <= SRAM_TOP and stack % 4 == 0 and vector & 1 and 8 <= vector < FLASH_SIZE):
        raise ValueError("转储开头的栈地址或复位向量不符合此主控的内存范围。")
    reset = vector & ~1
    if first[reset:reset + 2] in (b"\xff\xff", b"\0\0"):
        raise ValueError("复位入口的首个半字为空。")
    if first[APP_START:] != stock_vsb[VSB_HEADER:]:
        raise ValueError("转储中的应用区与已核验的原厂 1.06 更新主体不同，需要人工核对。")
    return sha256(first).hexdigest(), sha256(first[:APP_START]).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    parser.add_argument("--stock-vsb", type=Path,
                        default=Path(__file__).resolve().parent.parent / "official" / "KaossDJ_v0106.vsb")
    args = parser.parse_args()
    try:
        if args.first.samefile(args.second):
            raise ValueError("请提供两次读取产生的两个文件。")
        full, boot = verify(args.first.read_bytes(), args.second.read_bytes(), args.stock_vsb.read_bytes())
    except (OSError, ValueError) as error:
        parser.exit(1, f"核验失败。{error}\n")
    print(f"文件核验通过。64 KiB 完整镜像 SHA-256 {full}")
    print(f"20 KiB 引导区 SHA-256 {boot}")
    print("应用区与原厂 1.06 一致。硬件写回和恢复仍需实机验证。")


if __name__ == "__main__":
    main()
