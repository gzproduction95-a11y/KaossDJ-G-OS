"""Host-side collection of the frozen DSP audio window over typed USB IN requests."""
from argparse import ArgumentParser
from base64 import b64decode, b64encode
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from secrets import randbelow
from struct import pack, unpack_from
from time import monotonic, sleep
import json

from calibration_route import Block, Unknown
from dsp_trace_capture import DESCRIPTOR, FRAME, decode_capture
from dsp_trace_transfer import FrozenTrace, MAX_RAW, parse_message
from mcu_snapshot import SnapshotReader
from read_spi_diagnostic import USBConnection, save_new


@dataclass(frozen=True)
class DspWindow:
    session: int
    descriptor: bytes
    payload: bytes
    fragments: int
    master_trace: bool = False

    def channels(self):
        return decode_capture(self.descriptor, self.payload, master_trace=self.master_trace)

    @property
    def digest(self):
        return sha256(self.payload).hexdigest()


def mailbox(control, value=0):
    reply = control(0xc0, 0xd4, value, 0, 47)
    if reply is None or not 8 <= len(reply) <= 47:
        raise ValueError("无法读取 DSP 采集邮箱")
    generation, size = unpack_from("<II", reply)
    if len(reply) != size + 8:
        raise ValueError("DSP 邮箱长度不符")
    return generation, reply[8:]


def acknowledge(control, generation, data):
    """On an ambiguous response, inspect the mailbox before acknowledging again."""
    expected = pack("<I", generation)
    for _ in range(2):
        try:
            if control(0xc0, 0xd5, generation & 65535, generation >> 16, 4) == expected:
                return
        except (OSError, TimeoutError):
            pass
        current, pending = mailbox(control)
        if (current == generation and not pending) or current == ((generation + 1) & 0xffffffff):
            return
        if current != generation or pending != data:
            raise ValueError("DSP 邮箱在确认期间发生跳变")
    raise OSError("DSP 未释放已经读到的片段")


def read_dsp_window(control, session, frame_count, *, wait=lambda: sleep(0.003),
                    clock=monotonic, timeout=120, resident=False, master_trace=False):
    """The resident DSP binds a session and returns one requested fragment at a time."""
    if not 0 < session < 16384 or not 4 <= frame_count <= 576 or frame_count % 4:
        raise ValueError("无效的采集编号或窗口长度")
    if resident and (session >= 8192 or frame_count != 576):
        raise ValueError("机内采集使用 1–8191 的编号及固定 576 帧窗口")
    size = DESCRIPTOR.size + FRAME.size * frame_count + 4
    trace = FrozenTrace(session, size)
    received = fragments = 0
    last = None
    deadline = clock() + timeout
    retry_after = float("-inf")
    bind_next = True
    while received < size:
        now = clock()
        if now >= deadline:
            raise TimeoutError(f"DSP 采样未收齐（{received}/{size} 字节）")
        try:
            generation,data = mailbox(control)
        except TimeoutError:
            wait()
            continue
        if not data:
            if resident and now >= retry_after:
                # Avoid sending another request while the longest UART reply
                # (12.48 ms on the wire) or the native queue can still be busy.
                value = received//MAX_RAW+1
                if not received:
                    # A lost bind or an early request is harmless. Repeat both
                    # in turn until the first fragment confirms the session.
                    if bind_next:
                        value = 0x2000+session+1
                    bind_next = not bind_next
                try:
                    mailbox(control,value)
                except TimeoutError:
                    pass
                retry_after = clock() + 0.075
            wait()
            continue
        if last is not None and generation != ((last + 1) & 0xffffffff):
            raise ValueError("DSP 邮箱序号不连续")
        piece = parse_message(data)
        if piece is None or piece.session != session or piece.total != size:
            raise ValueError("DSP 片段与当前采集会话不符")
        if resident:
            if (piece.offset > received or piece.offset % MAX_RAW
                    or len(piece.data) != min(MAX_RAW, size - piece.offset)):
                raise ValueError("DSP 返回的片段偏离请求范围")
        # Duplicate fragments can have a new mailbox generation after retransmission.
        new_bytes = trace.received[piece.offset:piece.offset+len(piece.data)].count(0)
        trace.add(piece)
        acknowledge(control, generation, data)
        received += new_bytes
        if new_bytes:
            retry_after = float("-inf")
        fragments += 1
        last = generation
    descriptor, payload = trace.finish()
    window = DspWindow(session, descriptor, payload, fragments, master_trace=master_trace)
    window.channels()  # validate the committed frame count and descriptor before returning
    return window


@dataclass(frozen=True)
class CapturePair:
    dsp: DspWindow
    mcu_blocks: tuple

    def routes(self):
        from calibration_route import locate_matched_blocks
        return locate_matched_blocks(*self.dsp.channels(), self.mcu_blocks,allow_late_trigger=True)

    def master_delay(self):
        left, right = self.routes()
        expected_lanes = ((2, 1, 2, 1), (3, 1, 3, 1))
        lanes = tuple((r.adc_slot, r.adc_sign, r.return_slot, r.return_sign) for r in (left, right))
        if lanes != expected_lanes:
            raise Unknown("实测左右声道、极性或回送位置与当前 Master 固件的布线假设不同")
        return left.frames  # routes() has already verified equal delay on both sides.


def load_capture_pair(path):
    """Reconstruct the raw pair, independently of any saved routing annotation."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    try:
        session = doc["session"]
        if type(session) is not int or not 1 <= session <= 8191:
            raise ValueError("无效的取证编号")
        descriptor = b64decode(doc["descriptor_b64"], validate=True)
        payload = b64decode(doc["dsp_pcm_b64"], validate=True)
        if len(payload) != 576*FRAME.size:
            raise ValueError("DSP 数据必须包含完整的 576 帧")
        window = DspWindow(session, descriptor, payload, 0)
        if window.digest != doc["pcm_sha256"] or len(window.channels()[0]) != 576:
            raise ValueError("DSP 采样完整性校验失败")

        def stereo(channels):
            if len(channels) != 2 or any(len(channel) != 4 for channel in channels):
                raise ValueError("主控采样缺少完整的双声道数据")
            if any(type(sample) is not int or not -(1<<23) <= sample < (1<<23)
                   for channel in channels for sample in channel):
                raise ValueError("主控采样超出 24 位范围")
            return tuple(tuple(channel) for channel in channels)

        blocks = tuple(Block(block["frame"], stereo(block["adc"]), stereo(block["output"]))
                       for block in doc["mcu"])
        if tuple(block.frame for block in blocks) != (60, 124, 188):
            raise ValueError("主控采样顺序或帧号不正确")
        return CapturePair(window, blocks)
    except (KeyError, TypeError) as error:
        raise ValueError("采集记录缺少原始数据或字段类型不符") from error


@dataclass(frozen=True)
class MasterCapturePair:
    dsp: DspWindow
    mcu_blocks: tuple

    def route(self):
        from master_trace_route import locate_master_input
        return locate_master_input(self.dsp.descriptor,self.dsp.payload,self.mcu_blocks)


def read_pair(control, session, frames, *, master_trace=False, **polling):
    """Read both records on one configured connection after it has armed the MCU.

    control accepts the five USB setup fields. The caller owns this connection
    and its session number until it explicitly closes the measurement.
    """
    observer = SnapshotReader(lambda setup: control(*unpack_from("<BBHHH", setup)),
                              dual_receive=master_trace)
    read_blocks = observer.receive_blocks if master_trace else observer.blocks
    if observer.status(session).committed != 3:
        raise ValueError("主控尚未采满三组声音")
    first = read_blocks(session)
    window = read_dsp_window(control, session, frames, master_trace=master_trace, **polling)
    if read_blocks(session) != first:
        raise ValueError("两份声音在读回期间发生了变化")
    pair = MasterCapturePair if master_trace else CapturePair
    return pair(window, first)


class CalibrationConnection(USBConnection):
    """Permit only the three vendor IN requests used by the volatile sampler."""
    def control(self, kind, code, value, index, length):
        snapshot = (code == 0xdc and 1 <= value <= 8191 and 0 <= index <= 8
                    and length == (48 if 1 <= index <= 6 else 16))
        fragment = code == 0xd4 and 0 <= value <= 16384 and index == 0 and length == 47
        acknowledgement = code == 0xd5 and 0 <= value <= 65535 and 0 <= index <= 65535 and length == 4
        if kind != 0xc0 or not (snapshot or fragment or acknowledgement):
            raise ValueError("仅允许临时音频采集、片段读取和确认")
        return self._vendor_in(code,value,index,length,"读取音频取证",report_transient=True)


def take_calibration(control, session, *, wait=lambda: sleep(0.003), clock=monotonic,
                     master_trace=False):
    """Start once, wait for both records, and release the MCU observer."""
    if not 1 <= session <= 8191:
        raise ValueError("取证编号必须在 1–8191 之间")
    observer = SnapshotReader(lambda setup: control(*unpack_from("<BBHHH",setup)),
                              dual_receive=master_trace)

    def close():
        for _ in range(8):
            try:
                observer.close(session)
                return
            except TimeoutError:
                # A status refusal after close can mean only its reply was lost.
                try:
                    observer.status(session)
                except ValueError:
                    return
            except ValueError:
                pass  # The audio callback can own the slot briefly.
            wait()
        raise RuntimeError("主控暂未释放采集会话")

    try:
        state = observer.start(session)
    except TimeoutError:
        # A lost reply can leave the request active. Identify it without a second start.
        state = observer.status(session)
    try:
        deadline = clock()+4
        while state.committed != 3:
            if clock() >= deadline:
                raise TimeoutError("主控未采满三组声音")
            wait()
            state = observer.status(session)
        pair = read_pair(control,session,576,wait=wait,clock=clock,resident=True,master_trace=master_trace)
    except BaseException:
        try:
            close()
        except (OSError,RuntimeError,ValueError):
            pass   # Preserve the reason capture stopped.
        raise
    close()
    return pair


def main():
    parser = ArgumentParser(description="保存一次 KAOSS DJ 取证音频和线路测量")
    parser.add_argument("output",type=Path,help="新建采集 JSON，或读取已有采集 JSON")
    parser.add_argument("--validate-master", action="store_true",
                        help="只读取本地采集文件并复核 Master 声道与延迟")
    args = parser.parse_args()
    try:
        if args.validate_master:
            pair = load_capture_pair(args.output)
            summary = {"session":pair.dsp.session, "delay_frames":pair.master_delay(),
                       "routes":[asdict(route) for route in pair.routes()]}
            print(json.dumps(summary,ensure_ascii=False,indent=2))
            return
        if args.output.exists():
            raise ValueError("请选择尚不存在的输出文件")
        with CalibrationConnection() as device:
            pair = take_calibration(device.control,randbelow(8191)+1)
        summary = {"session":pair.dsp.session,"pcm_sha256":pair.dsp.digest}
        try:
            summary["routes"] = [asdict(route) for route in pair.routes()]
        except Unknown as error:
            summary["unresolved"] = str(error)
        evidence = dict(summary,mcu=[asdict(block) for block in pair.mcu_blocks],
                        descriptor_b64=b64encode(pair.dsp.descriptor).decode("ascii"),
                        dsp_pcm_b64=b64encode(pair.dsp.payload).decode("ascii"))
        save_new(args.output,json.dumps(evidence,ensure_ascii=False,indent=2).encode())
        print(json.dumps(summary,ensure_ascii=False,indent=2))
    except (ValueError,OSError,RuntimeError) as error:
        parser.exit(1,f"{error}\n")


if __name__ == "__main__":
    main()
