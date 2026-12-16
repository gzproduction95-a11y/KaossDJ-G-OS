"""R10.3 read-only monitor. Report queue counters and short-window peaks only."""
from argparse import ArgumentParser
from struct import unpack_from
from time import monotonic, sleep

from r6_monitor import USBConnection, CODE, INDEX, ssi


def pcm_peak(block):
    return max(abs(int.from_bytes(block[i:i+3], 'little', signed=True)) for i in range(0, 30, 3))


def sample(page):
    magic, produced, consumed, primed = unpack_from('<3IB', page(23))
    fill = (produced - consumed) & 0xffffffff
    if magic != 0x44555032 or fill > 128 or primed > 1:
        raise ValueError('播放状态无效，请确认 R10.3 正常开机。')
    incoming = max(pcm_peak(page(n)) for n in range(24,27))
    outgoing = max(pcm_peak(page(n)) for n in range(20,23))
    a = ssi(page(16))
    master = ssi(page(12), receive=True)
    if not a or not master:
        raise ValueError('音频数据格式不符。')
    a_level = max(abs(v & ~3) for v in a)
    return (produced, consumed, fill, primed, incoming, a_level, max(map(abs,master)), outgoing)


def main():
    args = ArgumentParser(description=__doc__)
    args.add_argument('--seconds', type=int, default=10, choices=range(1,61))
    duration = args.parse_args().seconds
    with USBConnection() as dev:
        def page(n):
            return dev._vendor_in(CODE,n,INDEX,32,'只读双向音频状态',report_transient=True)
        start = monotonic()
        print('秒 已收帧 已取帧 余量 播放中 USB来声 A回送 混音 USB录音')
        while monotonic() - start < duration:
            print(round(monotonic()-start,3), *sample(page), flush=True)
            sleep(.03)


if __name__ == '__main__':
    main()
