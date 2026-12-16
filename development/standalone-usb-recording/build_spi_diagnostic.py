"""Build a 1.06 research image exposing only the factory SPI read functions."""

import argparse
from hashlib import sha256
from pathlib import Path
from struct import iter_unpack, pack, unpack_from

from capture_profile import CONFIG_ADDRESS
from check_recording import VSB_SHA, assemble
from firmware_layout import (
    APP_ADDRESS, DELTA, TABLE_COPY, TABLE_COPY_RESUME, TABLE_END, TABLE_RELOCATED,
    table_delta, thumb_branch,
)

SETUP_HOOK = 0x8e36
STOCK_DISPATCH = 0xae40
USB_BOOT = 0xda58
USB_CONFIG_POINTER = 0xf940
MODE_HOOK = 0xd778
EARLY_KEYS_HOOK = 0x943e
CONFIG_HOOK = 0xabd4
STANDALONE_HOOKS = 0xff88
STANDALONE_CONFIG_OFFSET = 0x4c
FLASH_TEST_HOOK = 0x9672
STANDALONE_FLASH_TEST_OFFSET = 0x34
USB_CONFIG = bytes.fromhex("09 02 12 00 01 01 00 80 fa 09 04 00 00 00 ff 00 00 00")


def diagnostic_layout(stock, *, standalone=False, registers=False, early_keys=False):
    decoder = assemble("restore_control_table.S",
                       ("COMPACT_XOR_LAYOUT", f"COMPACT_DELTA_ADDRESS={DELTA:#x}"))
    delta = table_delta(stock, compact_xor=True)
    defines = ("STANDALONE_SPI_DIAGNOSTIC",) if standalone else ()
    if registers:
        if not standalone:
            raise ValueError("SPI 寄存器快照只用于独立模式取证")
        defines += ("SPI_REGISTER_SNAPSHOT",)
    if early_keys:
        if not registers:
            raise ValueError("早期按键入口需要独立模式的 SPI 寄存器取证配置")
        defines += ("EARLY_SPI_KEYS",)
    handler = assemble("spi_diagnostic_ep0.S", defines)
    boot = assemble("spi_diagnostic_boot.S", defines)
    handler_address = (DELTA + len(delta) + 3) & ~3
    boot_address = (handler_address + len(handler) + 3) & ~3
    descriptor_address = boot_address + len(boot)
    assert TABLE_RELOCATED + len(decoder) <= DELTA
    assert descriptor_address + len(USB_CONFIG) <= TABLE_END
    stock_offset = CONFIG_ADDRESS - APP_ADDRESS
    assert stock[stock_offset + 7:stock_offset + 9] == USB_CONFIG[7:9]
    return (handler_address, handler), (boot_address, boot), (descriptor_address, USB_CONFIG), decoder, delta


def standalone_chord(stock):
    key_table = unpack_from("<I", stock, 0xa1dc - APP_ADDRESS)[0] - APP_ADDRESS + 1
    keys = stock[key_table:key_table + 32]
    return (1 << keys.index(0x2b)) | (1 << keys.index(0x5a))


def build_spi_image(stock_vsb, *, standalone=False, registers=False, early_keys=False):
    if sha256(stock_vsb).hexdigest() != VSB_SHA:
        raise ValueError("需要原厂 KAOSS DJ 1.06 VSB")
    stock = stock_vsb[256:]
    handler, boot, descriptor, decoder, delta = diagnostic_layout(
        stock, standalone=standalone, registers=registers, early_keys=early_keys)
    copy = (pack("<H", 0x4640)
            + thumb_branch(TABLE_COPY + 2, TABLE_RELOCATED, link=True)
            + thumb_branch(TABLE_COPY + 6, TABLE_COPY_RESUME))
    assert stock[SETUP_HOOK - APP_ADDRESS:SETUP_HOOK - APP_ADDRESS + 4] == thumb_branch(
        SETUP_HOOK, STOCK_DISPATCH)
    assert stock[USB_BOOT - APP_ADDRESS:USB_BOOT - APP_ADDRESS + 4] == pack("<HH", 0xb508, 0xf7fb)
    assert stock[USB_CONFIG_POINTER - APP_ADDRESS:USB_CONFIG_POINTER - APP_ADDRESS + 4] == pack(
        "<I", CONFIG_ADDRESS)
    image = bytearray(stock)
    changes = [
        (TABLE_RELOCATED, decoder), (DELTA, delta), handler, boot, descriptor,
        (TABLE_COPY, copy), (SETUP_HOOK, thumb_branch(SETUP_HOOK, handler[0])),
    ]
    if standalone:
        hook_defines = (
            f"STANDALONE_SPI_CHORD={standalone_chord(stock):#x}",
            f"STANDALONE_SPI_BOOT={boot[0] | 1:#x}",
            f"STANDALONE_SPI_PROFILE={descriptor[0]:#x}",
        )
        if early_keys:
            hook_defines += ("EARLY_SPI_KEYS",)
        hooks = assemble("spi_standalone_hooks.S", hook_defines)
        tail = stock[STANDALONE_HOOKS - APP_ADDRESS:]
        assert all(byte == 0xff for byte in tail) and len(hooks) <= len(tail)
        if early_keys:
            startup_hook, original = EARLY_KEYS_HOOK, (0xea48, 0x0105)
        else:
            startup_hook, original = MODE_HOOK, (0x4810, 0x6800)
        assert stock[startup_hook - APP_ADDRESS:startup_hook - APP_ADDRESS + 4] == pack("<HH", *original)
        assert stock[CONFIG_HOOK - APP_ADDRESS:CONFIG_HOOK - APP_ADDRESS + 4] == pack("<HH", 0x5859, 0x884a)
        assert stock[FLASH_TEST_HOOK - APP_ADDRESS:FLASH_TEST_HOOK - APP_ADDRESS + 4] == pack("<HH", 0xf105, 0x0820)
        changes.extend(((STANDALONE_HOOKS, hooks),
                        (startup_hook, thumb_branch(startup_hook, STANDALONE_HOOKS)),
                        (FLASH_TEST_HOOK, thumb_branch(FLASH_TEST_HOOK, boot[0] + STANDALONE_FLASH_TEST_OFFSET)),
                        (CONFIG_HOOK, thumb_branch(CONFIG_HOOK, STANDALONE_HOOKS + STANDALONE_CONFIG_OFFSET))))
    else:
        changes.extend(((USB_BOOT, thumb_branch(USB_BOOT, boot[0])),
                        (USB_CONFIG_POINTER, pack("<I", descriptor[0]))))
    for address, blob in changes:
        offset = address - APP_ADDRESS
        image[offset:offset + len(blob)] = blob
    image[0x0e:0x10] = bytes(2)
    checksum = (-sum(word for (word,) in iter_unpack("<H", image))) & 0xffff
    image[0x0e:0x10] = pack("<H", checksum)
    return stock_vsb[:256] + image


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--standalone", action="store_true")
    parser.add_argument("--registers", action="store_true")
    parser.add_argument("--early-keys", action="store_true",
                        help="在普通启动把 PB3 拉高前判断取证按键，需同时指定 --standalone --registers")
    args = parser.parse_args()
    binary = build_spi_image(args.stock.read_bytes(), standalone=args.standalone,
                             registers=args.registers, early_keys=args.early_keys)
    with args.output.open("xb") as file:
        file.write(binary)
    print(sha256(binary).hexdigest(), args.output)
