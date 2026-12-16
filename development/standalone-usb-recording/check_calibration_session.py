"""Use one simulated MCU, one USB connection and the actual DSP FIFO stream to identify the audio route."""
from argparse import ArgumentParser
from base64 import b64encode
from collections import Counter, deque
from dataclasses import asdict, replace
from hashlib import sha256
from json import dumps
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from unittest import TestCase

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0

from calibration_readback import CalibrationConnection, load_capture_pair, read_pair, take_calibration
from calibration_route import Block, MissingAnchor, Route, Unknown, locate_matched_blocks
from capture_profile import capture_configuration
from check_dma_capture import DMA_BANKS, ISR, dma_fixture, ssi_words
from check_ep0 import enumerate_device, request
from check_master_gain_bridge import BASELINE_SHA
from check_mcu_snapshot_layout import TRACE_BOX, TRACE_REPLY, build_snapshot_layout
from check_recording import GAIN, HERE, MODE, OUTPUT, STATE, USB, VSB_SHA, call, read
from check_return_mode_matrix import AudioLink, ROM, word
from check_ssi_tx_measure import adc_samples
from check_ssi_tx_tag import decode
from dsp_trace_transfer import MAX_RAW, parse_message, sysex_messages
from firmware_layout import FLASH_CALLBACK
from mcu_snapshot import SLOT, SnapshotReader
from same_session_dsp import capture_rows

FRAMES = 576


def check_offline_archive(pair, *, supported):
    doc = {"session":pair.dsp.session, "pcm_sha256":pair.dsp.digest,
           "dsp_pcm_b64":b64encode(pair.dsp.payload).decode("ascii"),
           "descriptor_b64":b64encode(pair.dsp.descriptor).decode("ascii"),
           "mcu":[asdict(block) for block in pair.mcu_blocks],
           "routes":[{"frames":17}]}  # The offline analyzer must ignore saved annotations.
    with TemporaryDirectory() as directory:
        archive = Path(directory)/"capture.json"
        archive.write_text(dumps(doc),encoding="utf-8")
        retained = load_capture_pair(archive)
        if supported:
            assert retained.master_delay() == 13
        else:
            with TestCase().assertRaises(Unknown):
                retained.master_delay()
        doc["pcm_sha256"] = "0"*64
        archive.write_text(dumps(doc),encoding="utf-8")
        with TestCase().assertRaises(ValueError):
            load_capture_pair(archive)


def run_audio(receiver, stock, origin, upstream, source_lanes, signs, audio, *, ticks, send_at):
    pipe = receiver.pipe
    cpu = pipe.cpu
    baseline, completed, _ = dma_fixture(stock, None)
    # AudioLink has already installed UART and DMA ROM API tables for this MCU.
    # Supply only the missing DMA mode query, preserving the live UART table.
    entry = ROM + 0xf80
    cpu.mem_write(word(cpu, ROM+0x54)+0x40, pack("<I",entry|1))
    cpu.mem_write(entry, bytes.fromhex("7047"))
    def dma_mode(machine, *_):
        channel = machine.reg_read(UC_ARM_REG_R0)
        machine.reg_write(UC_ARM_REG_R0, 0 if channel in completed else 3)
    hook = cpu.hook_add(UC_HOOK_CODE,dma_mode,begin=entry,end=entry)
    other = sorted(set(range(4)) - set(source_lanes))
    for dev in (cpu,baseline):
        dev.mem_write(GAIN+2, pack("<hh",6001,8191))
        # The first ISR transmits the preceding output block. Both modeled
        # streams begin with silence, before receiving their first test input.
        dev.mem_write(OUTPUT, bytes(64))
    output = []
    try:
        for tick in range(ticks):
            if tick >= send_at:
                pipe.service(0xb996)  # original foreground call, conditionally queues the command
            channel,rx2,rx0,tx2,tx0 = DMA_BANKS[tick%2]
            completed.clear()
            completed.add(channel)
            src = [audio(origin + 4*tick + j - upstream) for j in range(4)]
            for dev in (cpu,baseline):
                dev.mem_write(STATE+rx2, ssi_words(row[k]*s for row in src for k,s in zip(source_lanes,signs)))
                dev.mem_write(STATE+rx0, ssi_words(row[k] for row in src for k in other))
            call(baseline,ISR)
            pipe.service(ISR)
            pairs = []
            for offset in (tx2,tx0):
                actual = read(cpu,STATE+offset,32)
                assert actual == read(baseline,STATE+offset,32), (tick,offset)
                pairs.append(decode(actual))
            output.extend(pairs[0][i:i+2] + pairs[1][i:i+2] for i in range(0,8,2))
    finally:
        cpu.hook_del(hook)
    return output


class SerialFeed:
    """Modeled serial pacing. Deliver one actual DSP frame after the previous one was released."""
    def __init__(self, receiver, wire):
        self.receiver = receiver
        self.frames = iter(sysex_messages(wire))
        self.packets = 0
        self.inject = ""
        self.failed = False

    def wait(self):
        frame = next(self.frames, None)
        if frame is None:
            raise RuntimeError("DSP stream ended early")
        self.deliver(frame)

    def deliver(self, frame):
        for offset in range(0,len(frame),13):
            self.receiver.feed(frame[offset:offset+13],2)
        self.packets += 1

    def control(self, *args):
        is_ack = args[1] == 0xd5 and self.packets == 3 and not self.failed
        if is_ack and self.inject == "before":
            self.failed = True
            raise TimeoutError("simulated lost request")
        result = self.receiver.pipe.transfer(request(*args))
        if is_ack and self.inject == "after":
            self.failed = True
            raise TimeoutError("simulated lost reply")
        return result


class RequestedFeed(SerialFeed):
    """Model the unlinked request path using the DSP's actual simulated replies."""
    def __init__(self, receiver, wire):
        super().__init__(receiver, wire)
        self.replies = {parse_message(frame).offset: frame for frame in self.frames}
        self.queue = deque()
        self.requests = Counter()
        self.now = 0
        self.session = parse_message(self.replies[0]).session
        self.bind_attempts = 0
        self.bound = False

    def clock(self):
        return self.now

    def control(self, *args):
        reply = super().control(*args)
        if args[1] != 0xd4 or not args[2]:
            return reply
        assert len(reply) == 8
        piece = args[2]-1
        before = len(self.receiver.wire)
        self.receiver.pipe.service(0xb996)
        wire = self.receiver.wire[before:]
        assert wire == bytes((0xb6,0x72,piece&127,0xb6,0x73,piece>>7))
        if piece >= 0x2000:
            assert piece-0x2000 == self.session
            self.bind_attempts += 1
            self.bound = self.bind_attempts > 1  # The first binding command is lost.
            return reply
        offset = MAX_RAW*piece
        self.requests[offset] += 1
        if not self.bound or offset == MAX_RAW and self.requests[offset] == 1:
            return reply  # No frame was enqueued.
        frame = self.replies[offset]
        at = self.now
        if offset == 2 * MAX_RAW:
            earlier = self.replies[MAX_RAW]  # Delayed repeated reply.
            at += len(earlier)*10/31250
            self.queue.append((at,earlier))
        self.queue.append((at + len(frame)*10/31250,frame))
        return reply

    def wait(self):
        self.now += 0.003
        if self.queue and self.queue[0][0] <= self.now:
            _, frame = self.queue.popleft()
            self.deliver(frame)
            if self.packets == 5:
                self.now += 0.25  # Host held off reading a published fragment.


def check(stock, application, session, *, origin, upstream, downstream, source_lanes,
          signs, wiring, ack_fault, send_at, control_lag, sim, assembler, objcopy, expect_overlap=True,
          missing_first=False):
    receiver = AudioLink(application)
    pipe = receiver.pipe
    enumerate_device(pipe,capture_configuration(stock,stock_alternate=2))
    pipe.cpu.mem_write(SLOT,pack("<I", FLASH_CALLBACK|1))
    reader = SnapshotReader(pipe.transfer)
    read_trace = request(0xc0,0xd4,length=47)
    assert pipe.transfer(read_trace) is None
    assert not receiver.wire
    # Opening and closing before the foreground poll cancels this request.
    assert reader.start(session+2).committed == 0
    assert reader.close(session+2).committed == 0
    pipe.service(0xb996)
    assert not receiver.wire
    assert reader.start(session).committed == 0
    closed = False
    try:
        # The USB handler is only a request. Even a foreground visit is inert
        # before the ordinary peer-ready flag and while Controller is selected.
        pipe.service(0xb996)
        assert not receiver.wire
        receiver.feed(bytes.fromhex("b07000"),2)
        assert read(pipe.cpu,USB,1) == b"\1"
        receiver.wire.clear()  # isolate the new command after the original handshake
        pipe.cpu.mem_write(MODE,b"\1")
        pipe.service(0xb996)
        assert not receiver.wire and pipe.transfer(read_trace) is None
        pipe.cpu.mem_write(MODE,b"\0")
        def audio(i):
            # Different analogue programme for each session, shared by both chips.
            return adc_samples(i+session*997)
        # Move the raw UART bytes from the MCU to the DSP with a configurable
        # delivery delay; the DSP observes them before its next four-frame callback.
        start = (origin+send_at*4+control_lag+3)&~3
        end = start+FRAMES
        tx = run_audio(receiver,stock,origin,upstream,source_lanes,signs,audio,
                       ticks=(end+abs(origin)+3)//4,send_at=send_at)
        command = bytes(receiver.wire)
        assert command == bytes.fromhex("b6707e")
        assert reader.status(session).committed == 3
        with TestCase().assertRaises(ValueError):
            reader.blocks(session+1)
        rows = []
        for t in range(end):
            index = t-origin-downstream
            returned = [((tx[index][k]<<4) & 0xffffff00) for k in wiring] if 0<=index<len(tx) else [0]*4
            rows.append(tuple(x<<8 for x in audio(t)) + tuple(returned))
        record = capture_rows(rows,session,sim=sim,assembler=assembler,objcopy=objcopy,
                              resident_trigger=(start,command))
        requested = session == 704
        feed = (RequestedFeed if requested else SerialFeed)(receiver,record.wire)
        feed.inject = ack_fault
        guards = (TRACE_BOX-4,TRACE_BOX+116,TRACE_REPLY+48)
        for guard in guards:
            pipe.cpu.mem_write(guard,b"KDJ!")
        for malformed in (bytes.fromhex("f04221787f727f0144010100f7"),
                          bytes.fromhex("f04221787f727f4b440101")+bytes(34)+bytes.fromhex("f7")):
            for start in range(0,len(malformed),13):
                receiver.feed(malformed[start:start+13],2)
        assert pipe.transfer(read_trace) == bytes(8)
        assert pipe.transfer(request(0xc0,0xd4,length=46)) is None
        assert pipe.transfer(request(0xc0,0xd4,16385,0,47)) is None
        assert pipe.transfer(request(0xc0,0xd4,1,1,47)) is None
        if session == 703:
            # Two replies arrive before the host acknowledges the first.
            feed.wait()
            pending = pipe.transfer(read_trace)
            assert len(pending) > 8
            receiver.feed(bytes.fromhex("f04221787f727f4b44010100f7"),2)
            assert pipe.transfer(read_trace) == pending
        if requested:
            class SimulatedCalibration(CalibrationConnection):
                def __init__(self):
                    self.starts = 0

                def _vendor_in(self, code, value, index, length, operation, *, report_transient=False):
                    assert report_transient
                    reply = feed.control(0xc0,code,value,index,length)
                    if (code,value,index) == (0xdc,session,7):
                        self.starts += 1
                        raise TimeoutError("lost response from the confirmed start")
                    return reply

            connection = SimulatedCalibration()
            with TestCase().assertRaises(ValueError):
                connection.control(0x40,0xe3,0,0,0)
            pair = take_calibration(connection.control,session,wait=feed.wait,clock=feed.clock)
            closed = True
            assert connection.starts == 1
        else:
            pair = read_pair(feed.control,session,FRAMES,wait=feed.wait)
        assert feed.failed == bool(ack_fault) and next(feed.frames,None) is None
        assert pair.dsp.payload == record.sealed[12:-4]
        assert all(read(pipe.cpu,guard,4)==b"KDJ!" for guard in guards)
        if requested:
            assert feed.requests == Counter(dict.fromkeys(feed.replies,1)) + Counter({0:1,MAX_RAW:1})
            assert feed.bound and feed.bind_attempts == 2
            assert not feed.queue and pair.dsp.fragments == len(feed.replies)+1
            print("Host requested each offset, retried a missing one, discarded a repeat, and tolerated a 250 ms pause.",
                  flush=True)
        if not expect_overlap:
            with TestCase().assertRaises(Unknown):
                pair.routes()
            print(f"Session {session}: USB records verified, but insufficient overlap refused calibration.",flush=True)
            return None
        actual = pair.routes()
        expected = tuple(Route(k,s,wiring.index(j),1,upstream+4+downstream)
                         for j,(k,s) in enumerate(zip(source_lanes,signs)))
        assert actual == expected
        if session in (703, 704):
            check_offline_archive(pair, supported=session == 703)
        if missing_first:
            with TestCase().assertRaises(MissingAnchor):
                locate_matched_blocks(*pair.dsp.channels(),pair.mcu_blocks)
        else:
            first, *later = pair.mcu_blocks
            damaged = Block(first.frame,tuple(tuple(s+137 for s in ch) for ch in first.adc),first.output)
            with TestCase().assertRaisesRegex(Unknown,"should have been within"):
                replace(pair,mcu_blocks=(damaged,*later)).routes()
        print(f"Session {session}, shared USB: {pair.dsp.fragments} fragments, {len(pair.dsp.payload)} DSP bytes, "
              f"3 MCU blocks, delay {actual[0].frames}, mapping {actual}, lost ACK {ack_fault} recovered.",flush=True)
        return actual
    finally:
        if not closed:
            reader.close(session)
        assert word(pipe.cpu,SLOT) == FLASH_CALLBACK|1
        assert pipe.transfer(read_trace) is None


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--sim",required=True)
    parser.add_argument("--assembler",required=True)
    parser.add_argument("--objcopy",required=True)
    tools = vars(parser.parse_args())
    stock = (HERE.parent/"official/KaossDJ_v0106.vsb").read_bytes()
    base = (HERE/"KaossDJ_1.06_Standalone_SSI0_48k_DIAGNOSTIC.vsb").read_bytes()
    assert sha256(stock).hexdigest()==VSB_SHA and sha256(base).hexdigest()==BASELINE_SHA
    application, _ = build_snapshot_layout(base,deferred=True,transport=True)
    first = check(stock[256:],application,703,origin=4,upstream=0,downstream=9,
                  source_lanes=(2,3),signs=(1,1),wiring=(2,3,0,1),ack_fault="after",
                  send_at=5,control_lag=19,**tools)
    second = check(stock[256:],application,704,origin=-11,upstream=5,downstream=17,
                   source_lanes=(3,2),signs=(-1,1),wiring=(2,3,1,0),ack_fault="before",
                   send_at=9,control_lag=43,**tools)
    assert first[0].frames == 13 and second[0].frames == 26
    late = check(stock[256:],application,707,origin=0,upstream=0,downstream=9,
                 source_lanes=(2,3),signs=(1,1),wiring=(2,3,0,1),ack_fault="",
                 send_at=3,control_lag=100,missing_first=True,**tools)
    assert late[0].frames == 13
    assert check(stock[256:],application,708,origin=0,upstream=0,downstream=9,
                 source_lanes=(2,3),signs=(1,1),wiring=(2,3,0,1),ack_fault="",
                 send_at=3,control_lag=172,expect_overlap=False,**tools) is None
