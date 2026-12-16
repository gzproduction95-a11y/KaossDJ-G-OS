"""Generate and analyze a single stereo recording test for the KAOSS DJ Master."""

import argparse
from array import array
import json
import math
from pathlib import Path
import sys
import wave

from analyze_capture import read_pcm


FREQUENCIES = (600, 1700)
SYNC_HZ = 2300
END_SECONDS = 45
SEGMENTS = (
    (0.25, 1.25, SYNC_HZ, SYNC_HZ),
    (3, 6, FREQUENCIES[0], 0),
    (7, 10, 0, FREQUENCIES[1]),
    (11, 15, *FREQUENCIES),
    (16, 17, *FREQUENCIES),
    (24, 25, *FREQUENCIES),
    (32, END_SECONDS, *FREQUENCIES),
)


def write_source(path):
    rate = 48000
    signal = array("h", [0]) * (END_SECONDS * rate * 2)
    tables = {hz: [math.sin(math.tau * hz * i / rate) for i in range(rate)]
              for hz in {0, SYNC_HZ, *FREQUENCIES}}
    fade = rate // 100
    for start, end, left, right in SEGMENTS:
        length = round((end - start) * rate)
        offset = round(start * rate) * 2
        left_tone, right_tone = tables[left], tables[right]
        for i in range(length):
            gain = 8192 * min(i / fade, (length - 1 - i) / fade, 1)
            signal[offset + 2 * i] = round(gain * left_tone[i % rate])
            signal[offset + 2 * i + 1] = round(gain * right_tone[i % rate])
    if sys.byteorder != "little":
        signal.byteswap()
    with path.open("xb") as file, wave.open(file, "wb") as wav:
        wav.setparams((2, 2, rate, 0, "NONE", "not compressed"))
        wav.writeframes(signal.tobytes())


def dbfs(level, full_scale):
    return round(20 * math.log10(max(level / full_scale, 1e-8)), 1)


def tone_level(samples, hz, rate):
    # Goertzel evaluates the probe frequency without requiring NumPy.
    coeff = 2 * math.cos(math.tau * hz / rate)
    previous = older = 0
    for sample in samples:
        older, previous = previous, sample + coeff * previous - older
    power = older * older + previous * previous - coeff * older * previous
    return math.sqrt(max(power, 0)) * 2 / len(samples)


def sync_start(channels, rate, full_scale):
    size = round(rate * 0.02)
    streak = 0
    for offset in range(0, len(channels[0]) - size + 1, size):
        match = False
        for channel in channels:
            block = channel[offset:offset + size]
            rms = math.sqrt(sum(value * value for value in block) / size)
            if rms > full_scale * 0.001 and tone_level(block, SYNC_HZ, rate) > 1.2 * rms:
                match = True
                break
        streak = streak + 1 if match else 0
        if streak == 12:
            return max(0, offset - 11 * size - round(0.25 * rate))
    raise ValueError("找不到开头的同步音。请核对是否从头播放，或用 --start 指定测试音在录音中的起点。")


def analyze(channels, rate, full_scale, start=None):
    if rate < 2 * SYNC_HZ + 1:
        raise ValueError("录音采样率太低，无法识别检测音。")
    if not any(any(channel) for channel in channels):
        raise ValueError("录音整段是数字静音，请另查切源状态和实体输出。")
    if start is None:
        start = sync_start(channels, rate, full_scale)
    if start < 0 or start + round(44.5 * rate) > len(channels[0]):
        raise ValueError("录音没有覆盖完整测试。请保留测试音结束前的录音。")

    def block(channel, begin, end):
        return channel[start + round(begin * rate):start + round(end * rate)]

    def level(hz, begin, end):
        return dbfs(max(tone_level(block(channel, begin, end), hz, rate) for channel in channels), full_scale)

    def rms(begin, end):
        segments = [block(channel, begin, end) for channel in channels]
        peak_rms = max(math.sqrt(sum(value * value for value in data) / len(data)) for data in segments)
        return dbfs(peak_rms, full_scale)

    def probe(hz, begin, end):
        signal = level(hz, begin, end)
        noise = level(hz, 10.2, 10.8)
        return {"present": signal >= -75 and signal >= noise + 12, "dbfs": signal}

    dry = max(rms(17.15 + step * 0.1, 17.25 + step * 0.1) for step in range(10))
    wet = max(rms(25.15 + step * 0.1, 25.25 + step * 0.1) for step in range(10))
    normal, low, restored = rms(32.4, 34.4), rms(38, 39.6), rms(42, 44)
    return {
        "start_seconds": round(start / rate, 3),
        "sample_rate": rate,
        "deck_a_only": probe(FREQUENCIES[0], 3.5, 5.5),
        "deck_b_only": probe(FREQUENCIES[1], 7.5, 9.5),
        "both_playing": {
            "deck_a": probe(FREQUENCIES[0], 11.5, 14.5),
            "deck_b": probe(FREQUENCIES[1], 11.5, 14.5),
        },
        "delay_tail": {"detected": wet >= -65 and wet >= dry + 12, "fx_off_dbfs": dry, "fx_on_dbfs": wet},
        "master": {"normal_dbfs": normal, "low_dbfs": low, "restored_dbfs": restored,
                   "change_db": round(low - normal, 1) if normal >= -65 else None},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group(required=True)
    options.add_argument("--make", type=Path, metavar="WAV")
    options.add_argument("--analyze", type=Path, metavar="WAV")
    parser.add_argument("--start", type=float, metavar="SECONDS")
    args = parser.parse_args()
    if args.start is not None and (args.make or not math.isfinite(args.start) or args.start < 0):
        parser.error("--start 只接受录音中的非负有限秒数")
    try:
        if args.make:
            write_source(args.make)
        else:
            rate, scale, samples = read_pcm(args.analyze)
            start = None if args.start is None else round(args.start * rate)
            print(json.dumps(analyze(samples, rate, scale, start), indent=2))
    except (OSError, ValueError, wave.Error) as error:
        parser.exit(1, f"{error}\n")
