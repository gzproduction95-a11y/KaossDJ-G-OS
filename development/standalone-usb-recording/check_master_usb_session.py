"""Test native USB and UART scheduling with a modeled host and DSP replies."""
from functools import reduce
from operator import xor
from struct import pack

from check_dsp_master_block_gate import session_frame
from check_dsp_mix import DUMP
from check_ep0 import ControlPipe, enumerate_device, request
from check_integrated import StartupPipe, USB_RESET, board_ready, controller_packets, finish_usb_startup, start_usb
from check_master_resident_startup import (CONTEXT, LOCAL_GUARD, OPEN_EVENT, READY, ROOT, STOCK, SUPERVISED_BASE,
                                          SUPERVISED_TEST_DELAY as DELAY, build_resident, read_boot,
                                          stage_peripherals)
from check_master_stage_loader import STAGE_SECTOR, add_stage
from check_recording import GAIN, INPUT, OUTPUT, STATE, read
from check_return_mode_matrix import AudioLink, word
from check_usb_timing import prepare_capture
from capture_profile import capture_configuration

TIMER_COUNT = 0x20004364
STOCK_UART_TASK = 0xb996
POLL = b"\xb6\x75\x4d"
OPEN, CLOSE = request(1, 11, 1, 1), request(1, 11, 0, 1)


def dsp_reply(seed, phase):
    digits = tuple((seed >> (7*i)) & 127 for i in range(5))
    body = ((0xb6, 0x72, 0x4d), *((0xb6, 0x73, d) for d in digits),
            (0xb6, 0x74, reduce(xor, digits, phase)), (0xb6, 0x75, phase))
    return b"".join(bytes(triple) for triple in body)


def command(seed, gain, action):
    return b"".join(bytes(piece) for piece in session_frame(seed, gain, action))


class Session:
    def __init__(self, stock, app, boot, payload, *, host=True, damaged_stage=False, delay=DELAY,
                 external_image=None, configuration=None):
        external = bytearray(add_stage(DUMP.read_bytes(), payload) if external_image is None else external_image)
        if damaged_stage:
            external[STAGE_SECTOR+32] ^= 1
        self.pipe = StartupPipe(app,boot=boot)
        self.cpu = self.pipe.cpu
        ControlPipe.service(self.pipe, 0xd944, instruction_limit=500_000)
        pb3 = []
        start_usb(self.pipe, controller=False, expected=True,
                  setup_peripherals=lambda cpu: stage_peripherals(cpu, boot, external, pb3, usb_startup=True))
        assert pb3 == [0, 8] and word(self.cpu, READY) == int(not damaged_stage)
        staged = bytes(len(payload)) if damaged_stage else payload
        assert read(self.cpu, SUPERVISED_BASE, len(payload)) == staged
        self.pipe.interrupt(bus_status=USB_RESET)
        if host:
            enumerate_device(self.pipe, configuration or capture_configuration(stock, stock_alternate=2))
        finish_usb_startup(self.pipe, host_configured=host)
        # Do not rely on zero-filled UI RAM or install the callback by hand.
        # The BL at CAB6 selects the control map and the UART mode.
        from check_recording import MODE
        from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP
        self.cpu.mem_write(MODE, b"\xa5")
        self.cpu.reg_write(UC_ARM_REG_SP, 0x20005ff8)
        self.cpu.emu_start(0xcab7,0xcaba,count=50000)
        assert self.cpu.reg_read(UC_ARM_REG_PC)==0xcaba
        assert read(self.cpu, MODE,1)==b"\0", "Standalone selected Controller"
        for base in (0x40008000,0x4000a000):
            if not any(a<=base<=b for a,b,_ in self.cpu.mem_regions()):
                self.cpu.mem_map(base,0x1000)
        self.link = AudioLink(app, pipe=self.pipe)
        self.link.feed(b"\xb0\x70\x00",source=2)
        assert self.link.wire==b"\xb6\x70\x7f"
        self.pipe.service(0x84c8)
        assert word(self.cpu, STATE+0x24)==LOCAL_GUARD|1
        self.level(6001)
        self.ticks = 0
        self.frame = 2046
        self.delay = delay

    def level(self, value):
        self.cpu.mem_write(GAIN+2, pack("<hh", value, 8192))

    def clock(self, ticks=4, *, host=True):
        self.ticks = (self.ticks+ticks) & 0xffffffff
        self.cpu.mem_write(TIMER_COUNT, pack("<I", self.ticks))
        if host:
            self.frame = (self.frame+ticks//4) & 0x7ff
        self.pipe.registers[0x0c:0x0e] = pack("<H", self.frame)
        start = len(self.link.wire)
        self.pipe.service(STOCK_UART_TASK)
        return bytes(self.link.wire[start:])

    def stream(self, opening):
        assert self.pipe.transfer(OPEN if opening else CLOSE) == b""

    def ack(self, seed, phase):
        data = dsp_reply(seed, phase)
        self.link.feed(data[:11], 2)
        assert word(self.cpu, CONTEXT+4) != phase
        self.link.feed(data[11:], 2)
        assert word(self.cpu, CONTEXT+4) == phase

    def start(self):
        self.stream(True)
        sent = self.clock()
        if not sent:
            sent = self.clock()
        seed = word(self.cpu, CONTEXT)
        assert seed and sent == command(seed, 6001, self.delay)
        return seed

    def stop(self, seed, *, unplugged):
        if not unplugged:
            self.stream(False)
        assert self.clock(32, host=not unplugged) == b""
        assert self.clock(32, host=not unplugged) == command(seed, 6001, 126)
        assert self.clock(64, host=not unplugged) == command(seed, 6001, 126)
        self.ack(seed, 10)
        self.level(-6109)
        assert self.clock(64, host=not unplugged) == POLL
        # Execute the staged audio callback; the two return banks need time
        # to drain before the native dry verification command may be sent.
        self.cpu.mem_write(INPUT, bytes(64))
        for remaining in range(3, -1, -1):
            self.pipe.service(LOCAL_GUARD)
            assert word(self.cpu, CONTEXT+56) == remaining
        assert self.clock(64, host=not unplugged) == command(seed, 6001, 127)
        self.ack(seed, 26)
        assert self.clock(64, host=not unplugged) == POLL
        self.ack(seed, 32)
        assert self.clock(64, host=not unplugged) == b""
        assert word(self.cpu, CONTEXT) == 0


def check_no_reply(stock, app, boot, payload, delay):
    for unplugged in (False, True):
        session = Session(stock, app, boot, payload, delay=delay)
        stock_pipe = ControlPipe(stock)
        seed = session.start()
        if unplugged:
            assert session.clock(64, host=False) == b""
        for attempt in range(8):
            pcm = pack("<16i", *((n+attempt)*0x120300 for n in range(16)))
            gains = pack("<hh", -7903+attempt*83, 14900-attempt*211)
            for cpu in (session.cpu, stock_pipe.cpu):
                cpu.mem_write(INPUT, pcm)
                cpu.mem_write(GAIN+2, gains)
            session.pipe.service(LOCAL_GUARD)
            stock_pipe.service(0x8100)
            assert read(stock_pipe.cpu, OUTPUT, 64) == read(session.cpu, OUTPUT, 64)
            sent = session.clock(64, host=not unplugged)
            expected = command(seed, 6001, delay)+POLL if attempt < 7 and not unplugged else b""
            assert sent == expected
        assert word(session.cpu, CONTEXT) == 0
        session.link.feed(dsp_reply(seed, 2), 2)
        assert word(session.cpu, CONTEXT+4) == 0
        assert not session.clock(64)
        session.level(6001)
        assert session.start() != seed
    print("No DSP reply: bounded retries, live factory A/B gains, stale reply refusal and a fresh open all passed.")


def main(*, delay=DELAY, combined=None, abort_ready=False):
    stock = STOCK.read_bytes()[256:]
    boot = read_boot(ROOT/"incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip")
    app, payload, _ = build_resident(stock, boot, delay=delay,abort_ready=abort_ready)
    if combined is not None:
        app = combined
    for unplugged in (False, True):
        session = Session(stock, app, boot, payload, delay=delay)
        if unplugged:
            session.ticks = 0xfffffff0
        assert session.clock() == session.clock() == b""
        seed = session.start()
        assert session.clock(60) == b""
        assert session.clock() == command(seed, 6001, delay) + POLL
        session.ack(seed, 2)
        assert session.clock(64) == POLL
        session.ack(seed, 3)
        session.stop(seed, unplugged=unplugged)
        if unplugged:
            assert read(session.cpu, STATE+9, 1) == b"\x01"
            old_event = word(session.cpu, OPEN_EVENT)
            assert all(session.clock(64) == b"" for _ in range(3))
            assert word(session.cpu, OPEN_EVENT) == old_event and word(session.cpu, CONTEXT) == 0
        session.level(6001)
        later_seed = session.start()
        assert later_seed != seed
        session.link.feed(dsp_reply(seed, 2), 2)
        assert word(session.cpu, CONTEXT+4) == 0
    charging = Session(stock, app, boot, payload, host=False)
    assert all(charging.clock(64, host=False) == b"" for _ in range(40))
    assert word(charging.cpu, CONTEXT) == word(charging.cpu, OPEN_EVENT) == 0
    damaged = Session(stock, app, boot, payload, damaged_stage=True)
    damaged.stream(True)
    assert all(damaged.clock(64) == b"" for _ in range(8))
    assert word(damaged.cpu, CONTEXT) == 0
    original_controller, supervised_controller = (
        prepare_capture(stock, body, controller=True, boot=boot) for body in (stock, app)
    )
    assert controller_packets(original_controller) == controller_packets(supervised_controller)
    assert word(supervised_controller.cpu, OPEN_EVENT) == 0
    check_no_reply(stock, app, boot, payload, delay)
    print("Native EP0, cold SPI loading and foreground UART: open, lost stop reply, close and unplug passed.")
    print("Charging and a corrupt stage sent no commands; stale USB or UART state could not restart recording.")
    print("Controller packets matched stock.")


if __name__ == "__main__":
    main()
