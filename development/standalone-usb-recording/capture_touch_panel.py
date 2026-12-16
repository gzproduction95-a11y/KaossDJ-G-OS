"""Guide a KAOSS DJ platter test and save original panel bytes to JSONL."""

import argparse
from datetime import datetime
import json
from pathlib import Path
from struct import unpack
import sys
import time

from read_spi_diagnostic import USBConnection

REQUEST = 0xE6
INDEX = 0x5044
PERIOD = 0.025
PHASES = (
    ("short_idle", 8, 3, "双手离开面板。"),
    ("short_left_circle", 8, 5, "只用一根手指沿左盘外圈慢慢绕一圈。"),
    ("short_right_circle", 8, 5, "只用一根手指沿右盘外圈慢慢绕一圈。"),
    ("extended_idle", 14, 3, "双手离开面板。"),
    ("left_circle", 14, 7, "只用一根手指沿左盘外圈慢慢绕两圈。"),
    ("left_12_radial", 14, 8, "在左盘 12 点方向，沿同一条直线内外往返三次。"),
    ("left_3_radial", 14, 8, "在左盘 3 点方向，沿同一条直线内外往返三次。"),
    ("right_circle", 14, 7, "只用一根手指沿右盘外圈慢慢绕两圈。"),
    ("right_12_radial", 14, 8, "在右盘 12 点方向，沿同一条直线内外往返三次。"),
    ("right_3_radial", 14, 8, "在右盘 3 点方向，沿同一条直线内外往返三次。"),
    ("extended_idle_end", 14, 3, "双手离开面板。"),
)


def decode(data):
    if len(data) != 24:
        raise RuntimeError(f"诊断包长度异常（{len(data)} / 24）")
    sequence, error, length, reserved, raw = unpack("<IIBB14s", data)
    if not sequence:
        if any(data):
            raise RuntimeError("诊断空包格式异常")
        return None
    if reserved or length not in (8, 14) or any(raw[length:]) or (error and any(raw)):
        raise RuntimeError("诊断数据格式异常")
    if error:
        return {"seq": sequence, "length": length, "i2c_status": error}
    check = (sum(raw[:4]) & 255) == raw[4] and (sum(raw[5:7]) & 255) == raw[7]
    return {"seq": sequence, "length": length, "i2c_status": 0, "checksum_ok": check,
            "raw": list(raw[:length]), "left": raw[2], "right": raw[3]}


class Reader:
    def __init__(self, connection):
        self.connection = connection
        self.sequence = None

    def read(self, value):
        length = 24 if value else 4
        return self.connection._vendor_in(REQUEST, value, INDEX, length, "读取触摸面板诊断")

    def identify(self):
        if self.read(0) != b"KTP1":
            raise RuntimeError("未收到 KTP1。请检查是否已安装诊断版，并以 Controller 档重新上电")

    def sample(self, requested):
        record = decode(self.read(requested))
        if record is None or self.sequence == record["seq"]:
            return None
        self.sequence = record["seq"]
        return record if record["length"] == requested else None


def collect(reader, length, seconds):
    # Discard the last record of the preceding phase and arm a fresh read.
    reader.sample(length)
    start = time.monotonic()
    while time.monotonic() - start < seconds:
        tick = time.monotonic()
        record = reader.sample(length)
        if record is not None:
            yield {**record, "t_ms": round((tick - start) * 1000)}
        time.sleep(max(0, PERIOD - (time.monotonic() - tick)))


def summarize(records):
    valid = [record for record in records if record.get("checksum_ok")]
    return {
        "samples": len(records),
        "valid": len(valid),
        "i2c_errors": sum(bool(record["i2c_status"]) for record in records),
        "bad_checksum": sum(record.get("checksum_ok") is False for record in records),
        "left_contact": sum(bool(record["left"]) for record in valid),
        "right_contact": sum(bool(record["right"]) for record in valid),
        "extra_values_per_byte": [sorted({record["raw"][i] for record in valid}) for i in range(8, 14)]
        if valid and valid[0]["length"] == 14 else [],
    }


def capture(reader, output):
    def write(**record):
        print(json.dumps(record, ensure_ascii=False), file=output, flush=True)

    write(type="session", signature="KTP1", when=datetime.now().astimezone().isoformat(),
          sample_period_ms=round(PERIOD * 1000))
    for code, length, seconds, prompt in PHASES:
        input(f"\n{prompt} 准备好后按回车。")
        print(f"开始，约 {seconds} 秒。", flush=True)
        write(type="phase", phase=code, requested_length=length, seconds=seconds)
        samples = []
        for record in collect(reader, length, seconds):
            samples.append(record)
            write(type="sample", phase=code, **record)
        stats = summarize(samples)
        write(type="summary", phase=code, **stats)
        print(f"收到 {stats['samples']} 帧，有效 {stats['valid']} 帧，"
              f"总线错误 {stats['i2c_errors']} 帧，校验失败 {stats['bad_checksum']} 帧。")
        if code == "short_idle" and not stats["valid"]:
            raise RuntimeError("原厂 8 字节基线无有效数据，无法比较")
        if code == "extended_idle" and not stats["valid"]:
            raise RuntimeError("14 字节读取未获得有效基线。当前结果已保存，请发回日志")
    write(type="complete")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true", help="各尝试读取 8 和 14 字节")
    group.add_argument("--output", type=Path, help="按提示采集并保存到新的 JSONL 文件")
    args = parser.parse_args()
    try:
        with USBConnection() as connection:
            reader = Reader(connection)
            reader.identify()
            print("已连接触摸面板诊断版 KTP1。", flush=True)
            if args.check:
                for length in (8, 14):
                    stats = summarize(list(collect(reader, length, 1)))
                    print(f"{length} 字节检查  " + json.dumps(stats, ensure_ascii=False))
                    if not stats["valid"]:
                        raise RuntimeError(f"{length} 字节读取暂无有效帧")
            else:
                with args.output.open("x", encoding="utf-8") as output:
                    print(f"采集文件 {args.output}", flush=True)
                    capture(reader, output)
    except (EOFError, KeyboardInterrupt, RuntimeError, OSError) as error:
        print(f"采集结束。{error} 已记录的数据会保留。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
