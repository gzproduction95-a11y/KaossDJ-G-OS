"""Read the KAOSS DJ SPI diagnostic firmware through its USB control endpoint."""

import argparse
import ctypes as c
from ctypes.util import find_library
from hashlib import sha256
from io import BytesIO
import json
from os import link
from pathlib import Path
from struct import unpack_from
from tempfile import NamedTemporaryFile
from zipfile import ZipFile

USB_ID = (0x0944, 0x0301)
RANGE_BYTES = 0xf0000
CHUNK_BYTES = 60
DEVICE_IN = 0xc0
READ_ID = 0xa0
READ_FLASH = 0xa1
READ_RETURN_STATUS = 0xa2
REGISTERS = ("SSI3_CR0", "SSI3_CR1", "SSI3_CPSR", "PORTD_DIR", "PORTD_AFSEL",
             "PORTD_DEN", "PORTD_PCTL", "PORTD_DATA")
REGISTER_REPLY_BYTES = 8 + len(REGISTERS) * 4
NO_CHIP_ID = (bytes(3), b"\xff" * 3)
SAMPLE_OFFSETS = (0, 0x100, 0x1000, RANGE_BYTES - CHUNK_BYTES)


def read_id_reply(control):
    response = control(DEVICE_IN, READ_ID, 0, 0, 8)
    signature = response[:4]
    if len(response) != 8 or signature not in (b"KDJ1", b"KDJ2", b"KDJ3") or response[7] != 0:
        raise RuntimeError("没有收到 KAOSS DJ SPI 取证版的有效身份响应")
    return signature, response[4:7]


def read_identity(control):
    signature, identity = read_id_reply(control)
    if identity in NO_CHIP_ID:
        raise RuntimeError(f"{signature.decode()} 的 SPI 未返回有效的 JEDEC ID（{identity.hex(' ')}）")
    return signature, identity


def read_return_status(control):
    response = control(DEVICE_IN, READ_RETURN_STATUS, 0, 0, 1)
    if response not in (b"\0", b"\1"):
        raise RuntimeError("设备没有返回有效的回录命令状态")
    return response == b"\1"


def read_registers(control):
    response = control(DEVICE_IN, READ_ID, 0, 0, REGISTER_REPLY_BYTES)
    if len(response) != REGISTER_REPLY_BYTES or response[:4] != b"KDJ3" or response[7] != 0:
        raise RuntimeError("设备没有返回 KDJ3 的 SPI 寄存器快照")
    registers = dict(zip(REGISTERS, unpack_from("<8I", response, 8)))
    cr0, cr1, prescale, direction, alternate, digital, mux, pins = registers.values()
    return {
        "reader": "KDJ3",
        "jedec_id": response[4:7].hex(" "),
        "registers": {name: f"0x{value:08x}" for name, value in registers.items()},
        "mcu_checks": {
            "spi_enabled_master_no_loopback": cr1 & 7 == 2,
            "spi_mode_3_eight_bits": cr0 & 0xff == 0xc7,
            "spi_clock_divider": (((cr0 >> 8) & 0xff) + 1) * (prescale & 0xff),
            "clock_and_data_pins_muxed_to_ssi3": alternate & 0xf == 0xd and mux & 0xff0f == 0x1101,
            "all_four_spi_pins_digital_enabled": digital & 0xf == 0xf,
            "chip_select_is_output_and_idle_high": bool(direction & pins & 2),
            "spi_rx_high_when_idle": bool(pins & 4),
        },
    }


def read_block(control, offset, length):
    block = control(DEVICE_IN, READ_FLASH, offset & 0xffff, offset >> 16, length)
    if len(block) != length:
        raise RuntimeError(f"地址 0x{offset:06x} 只收到 {len(block)} / {length} 字节")
    return block


def read_diagnostic(control):
    snapshot = read_registers(control)
    samples = {f"0x{offset:06x}": {"matched": None} for offset in SAMPLE_OFFSETS}
    errors = []
    for name in ("bytes", "repeat_bytes"):
        for offset in SAMPLE_OFFSETS:
            address = f"0x{offset:06x}"
            item = samples[address]
            try:
                item[name] = read_block(control, offset, CHUNK_BYTES).hex(" ")
            except RuntimeError as error:
                errors.append(f"{address} {name}: {error}")
                continue
            if name == "repeat_bytes" and "bytes" in item:
                item["matched"] = item["bytes"] == item[name]
                if item["matched"]:
                    del item[name]
                else:
                    errors.append(f"{address} 两次样本不同")
    if errors:
        snapshot["sample_error"] = " / ".join(errors)
    return {**snapshot, "samples": samples}


def _capture_twice(control, identity, progress, sizes, read_id, *, progress_parts=4):
    copies = []
    for pass_number, chunk in enumerate(sizes, 1):
        data = bytearray()
        for offset in range(0, RANGE_BYTES, chunk):
            length = min(chunk, RANGE_BYTES - offset)
            data.extend(read_block(control, offset, length))
            if len(data) * progress_parts // RANGE_BYTES > offset * progress_parts // RANGE_BYTES:
                progress(pass_number, len(data), RANGE_BYTES)
        if read_id(control) != identity:
            raise RuntimeError("两次读取期间取证接口或 SPI 芯片身份变化")
        copies.append(data)
    if copies[0] != copies[1]:
        mismatch = next(index for index, (a, b) in enumerate(zip(*copies)) if a != b)
        raise RuntimeError(f"两次读取内容不同，首个差异在 0x{mismatch:06x}")
    return bytes(copies[0])


def capture(control, identity, progress, *, progress_parts=4):
    return _capture_twice(control, identity, progress, (CHUNK_BYTES, CHUNK_BYTES), read_identity,
                          progress_parts=progress_parts)


def repeated_capture(data):
    # Two cycles, possibly followed by a partial one. The second copy of the
    # first half must start within the first period, even for a non-power-of-two period.
    half = (len(data) + 1) // 2
    period = data.find(data[:half], 1)
    return period > 0 and data[period:] == data[:-period]


def capture_unidentified(control, progress):
    identity = read_id_reply(control)
    if identity[0] != b"KDJ3" or identity[1] not in NO_CHIP_ID:
        raise RuntimeError("此模式仅接受 KDJ3 返回全 00 或全 FF 的芯片身份")
    snapshot = read_diagnostic(control)
    if snapshot["jedec_id"] != identity[1].hex(" "):
        raise RuntimeError("读取寄存器时芯片身份响应变化")
    if "sample_error" in snapshot:
        raise RuntimeError(snapshot["sample_error"])
    samples = {int(address, 16): bytes.fromhex(item["bytes"])
               for address, item in snapshot["samples"].items()}
    if len(set(samples.values())) < 2 or not any(len(set(block)) > 1 for block in samples.values()):
        raise RuntimeError("四处样本缺少随地址变化的非均匀数据")
    # Different second-pass boundaries expose reads that repeat or shift at each USB request.
    data = _capture_twice(control, identity, progress, (CHUNK_BYTES, CHUNK_BYTES - 1), read_id_reply)
    for address, block in samples.items():
        if data[address:address + len(block)] != block:
            raise RuntimeError(f"完整读取与先前 0x{address:06x} 的样本不同")
    if repeated_capture(data):
        raise RuntimeError("所读范围循环重复，无法验证地址有效")
    metadata = {"chip_identity_verified": False, "reader": "KDJ3", "jedec_id": snapshot["jedec_id"],
                "length": len(data), "sha256": sha256(data).hexdigest(), "snapshot": snapshot,
                "two_matching_reads": True, "read_sizes": [CHUNK_BYTES, CHUNK_BYTES - 1]}
    archive = BytesIO()
    with ZipFile(archive, "w") as out:
        out.writestr("unidentified-spi.bin", data)
        out.writestr("capture.json", json.dumps(metadata, ensure_ascii=False, indent=2))
    return archive.getvalue(), metadata


def save_new(path, payload):
    parent = path.parent.resolve(strict=True)
    with NamedTemporaryFile(dir=parent, prefix=".kaoss-spi-") as file:
        file.write(payload)
        file.flush()
        link(file.name, parent / path.name)


class USBConnection:
    def __init__(self):
        paths = (find_library("usb-1.0"),
                 "/opt/homebrew/opt/libusb/lib/libusb-1.0.dylib",
                 "/usr/local/opt/libusb/lib/libusb-1.0.dylib")
        for path in filter(None, paths):
            try:
                self.lib = c.CDLL(path)
                break
            except OSError:
                continue
        else:
            raise RuntimeError("未找到 libusb 1.0")
        pointer = c.c_void_p
        device_list = c.POINTER(pointer)
        signatures = (
            ("init", c.c_int, c.POINTER(pointer)), ("exit", None, pointer),
            ("get_device_list", c.c_ssize_t, pointer, c.POINTER(device_list)),
            ("free_device_list", None, device_list, c.c_int),
            ("get_device_descriptor", c.c_int, pointer, pointer),
            ("open", c.c_int, pointer, c.POINTER(pointer)), ("close", None, pointer),
            ("control_transfer", c.c_int, pointer, c.c_uint8, c.c_uint8,
             c.c_uint16, c.c_uint16, pointer, c.c_uint16, c.c_uint),
            ("error_name", c.c_char_p, c.c_int),
        )
        for name, returns, *params in signatures:
            function = getattr(self.lib, f"libusb_{name}")
            function.restype, function.argtypes = returns, params
        self.context = pointer()
        self.handle = pointer()

    def check(self, result, operation):
        if result < 0:
            error = self.lib.libusb_error_name(result).decode()
            raise RuntimeError(f"{operation}失败（{error}）")
        return result

    def __enter__(self):
        lib = self.lib
        self.check(lib.libusb_init(c.byref(self.context)), "初始化 USB")
        try:
            devices = c.POINTER(c.c_void_p)()
            count = self.check(lib.libusb_get_device_list(self.context, c.byref(devices)), "枚举 USB")
            try:
                matches = []
                descriptor = c.create_string_buffer(18)
                for index in range(count):
                    device = devices[index]
                    if lib.libusb_get_device_descriptor(device, descriptor) == 0:
                        if unpack_from("=HH", descriptor, 8) == USB_ID:
                            matches.append(device)
                if len(matches) != 1:
                    raise RuntimeError(f"需要恰好一台 KAOSS DJ（0944:0301），当前找到 {len(matches)} 台")
                self.check(lib.libusb_open(matches[0], c.byref(self.handle)), "打开 KAOSS DJ")
            finally:
                lib.libusb_free_device_list(devices, 1)
        except BaseException:
            lib.libusb_exit(self.context)
            raise
        return self

    def __exit__(self, *_):
        self.lib.libusb_close(self.handle)
        self.lib.libusb_exit(self.context)

    def control(self, kind, code, value, index, length):
        spi = code in (READ_ID, READ_FLASH) and 1 <= length <= CHUNK_BYTES
        status = code == READ_RETURN_STATUS and (value, index, length) == (0, 0, 1)
        if kind != DEVICE_IN or not (spi or status):
            raise ValueError("取证工具只允许读取 SPI 或回录命令状态")
        operation = "读取回录命令状态" if status else f"读取 SPI，命令 0x{code:02x}，地址 0x{(index << 16 | value):06x}"
        return self._vendor_in(code,value,index,length,operation)

    def _vendor_in(self, code, value, index, length, operation, *, report_transient=False):
        data = c.create_string_buffer(length)
        result = self.lib.libusb_control_transfer(self.handle,DEVICE_IN,code,value,index,data,length,1000)
        if report_transient and result == -7:  # LIBUSB_ERROR_TIMEOUT
            raise TimeoutError(f"{operation}超时")
        if report_transient and result == -9:  # LIBUSB_ERROR_PIPE, the firmware stalled EP0
            return None
        count = self.check(result, operation)
        return data.raw[:count]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--probe", action="store_true", help="只读取芯片身份")
    group.add_argument("--registers", action="store_true", help="读取 KDJ3 的主控状态与四处 SPI 数据样本")
    group.add_argument("--return-status", action="store_true", help="读取 48 kHz 回录取证候选的切源命令状态")
    group.add_argument("--output", type=Path, help="新建文件，保存两次一致的读取结果")
    group.add_argument("--unidentified-output", type=Path, metavar="FILE.zip",
                       help="芯片身份全 00 或全 FF 时，单独保存地址验证通过的数据及未确认身份说明")
    args = parser.parse_args(argv)
    output_path = args.output or args.unidentified_output
    if args.unidentified_output and args.unidentified_output.suffix.lower() != ".zip":
        parser.exit(1, "未确认身份的取证包须使用 .zip 文件名。\n")
    if output_path and output_path.exists():
        parser.exit(1, "输出路径已存在。请选择新的文件名。\n")
    try:
        with USBConnection() as connection:
            if args.return_status:
                print(json.dumps({"return_command_queued": read_return_status(connection.control)}))
            elif args.registers:
                result = read_diagnostic(connection.control)
                print(json.dumps(result, indent=2, ensure_ascii=False))
                if "sample_error" in result:
                    parser.exit(1)
            elif args.unidentified_output:
                archive, metadata = capture_unidentified(connection.control, lambda n, done, total:
                    print(f"第 {n} 遍 {done}/{total} 字节", flush=True))
                save_new(args.unidentified_output, archive)
                print(f"芯片身份未确认（{metadata['jedec_id']}），两遍数据一致。"
                      f"原始数据 SHA-256 {metadata['sha256']}  {args.unidentified_output}")
            else:
                identity = read_identity(connection.control)
                signature, chip_id = identity
                print(f"{signature.decode()} SPI JEDEC ID {chip_id.hex(' ')}", flush=True)
                if args.output:
                    data = capture(connection.control, identity, lambda n, done, total:
                                   print(f"第 {n} 遍 {done}/{total} 字节", flush=True))
                    save_new(args.output, data)
                    print(f"{sha256(data).hexdigest()}  {args.output}")
    except (OSError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
