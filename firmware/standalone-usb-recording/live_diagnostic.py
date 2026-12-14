"""切到组合诊断固件的实时采样模式，保存一次 Master 和主控输入。"""
from argparse import ArgumentParser
from base64 import b64encode
from contextlib import ExitStack
from dataclasses import asdict
from json import dumps
from pathlib import Path
from secrets import randbelow
from time import monotonic, sleep

from calibration_readback import CalibrationConnection, take_calibration
from calibration_route import Unknown
from read_spi_diagnostic import save_new
from universal_diagnostic import CAPABILITY

LIVE = b"KDL1\x01\0\0\0"


class LiveConnection(CalibrationConnection):
    def profile(self):
        return self._vendor_in(0xd9,0,0,8,"识别实时采样",report_transient=True) == LIVE

    def select_live(self):
        candidate = self._vendor_in(0xd7,0,0,len(CAPABILITY),"识别读存储模式",report_transient=True)
        if candidate != CAPABILITY:
            raise ValueError("请在 Standalone 档按住 A、B 插 USB，进入读存储模式")
        status = self.lib.libusb_control_transfer(self.handle,0x40,0xd8,0,0,None,0,1000)
        if status == -9:
            raise ValueError("这份固件没有开放实时采样。需要安装组合诊断版")
        # USB can disappear before the acknowledgement reaches the Mac.
        if status not in (0,-4,-7):
            self.check(status,"选择实时采样")


def collect(*, connect=LiveConnection, clock=monotonic, wait=sleep):
    session = 1+randbelow(8191)
    with connect() as device:
        if device.profile():
            return take_calibration(device.control,session,master_trace=True)
        device.select_live()
    deadline = clock()+10
    while clock() < deadline:
        with ExitStack() as opened:
            try:
                device = opened.enter_context(connect())
                ready = device.profile()
            except (OSError,RuntimeError):
                ready = False
            if ready:
                return take_calibration(device.control,session,master_trace=True)
        wait(0.15)
    raise TimeoutError("实时采样接口没有重新出现。请检查当前固件及外部闪存里的采样程序")


def encode_capture(pair):
    result = {"profile":"KDL1","session":pair.dsp.session,"sample_rate":48000,
              "dsp_pcm_sha256":pair.dsp.digest,"dsp_pcm_b64":b64encode(pair.dsp.payload).decode("ascii"),
              "descriptor_b64":b64encode(pair.dsp.descriptor).decode("ascii"),
              "mcu_receive":[asdict(block) for block in pair.mcu_blocks]}
    try:
        result["master_input"] = asdict(pair.route())
    except Unknown as exc:
        result["master_input"] = None
        result["alignment_error"] = str(exc)
    return (dumps(result,ensure_ascii=False,indent=2)+"\n").encode()


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path,help="新建 JSON 采样文件")
    args = parser.parse_args()
    if args.output.exists():
        parser.exit(1,"输出文件已经存在。请另选文件名\n")
    try:
        saved = encode_capture(collect())
        save_new(args.output,saved)
    except (OSError,RuntimeError,ValueError) as exc:
        parser.exit(1,f"{exc}\n")
    print(f"已保存 {args.output.resolve()}")


if __name__ == "__main__":
    main()
