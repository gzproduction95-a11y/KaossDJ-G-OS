"""Execute stock mode selection and audio UART transmission with modeled ROM I/O."""

import argparse
from collections import deque
from hashlib import sha256
from itertools import product
from pathlib import Path
from struct import pack, unpack

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
)

from check_ep0 import ControlPipe
from check_integrated import BOOT_PINS
from check_recording import MODE, STATE, USB, VSB_SHA, read

ROM = 0x01000000
UART_STATE = 0x2000297c
UART_QUEUE = UART_STATE + 0x0c
UART_BASE = 0x4000d000
UART_VECTOR = 0x16
VTOR = 0xe000ed08
PARSER_STATE = 0x20005100
BRIDGE_MODE = 0x20002ad0
CALLBACK_SLOT = STATE + 0x24
SSI_PORTS = (0x40008000, 0x4000a000)
SYNC_PIN = (0x40027000, 0x20)
ROM_SLOTS = {
    0x14: (0x0c, 0x14, 0x1c, 0x2c, 0x30, 0x34, 0x3c, 0x44, 0x48, 0x4c, 0x50),  # UART
    0x18: (0x04, 0x08, 0x0c, 0x10, 0x1c, 0x24, 0x28, 0x30, 0x34),
    0x20: (0x00, 0x10, 0x2c, 0x38, 0x4c, 0x54, 0x68),
    0x44: (0x18, 0x60),            # SysCtl
    0x48: (0x00, 0x04, 0x08, 0x0c, 0x18),  # NVIC, also used by USB
    0x54: (0x00, 0x14, 0x2c, 0x30),  # uDMA
}
UART_SETUP_ARGS = {(0x20, 0x68): 1, (0x20, 0x54): 2, (0x14, 0x14): 4}


def word(cpu, address):
    return unpack("<I", read(cpu, address, 4))[0]


class AudioLink:
    def __init__(self, stock, *, sync="toggle", pipe=None):
        self.pipe = ControlPipe(stock) if pipe is None else pipe
        self.cpu = self.pipe.cpu
        self.wire = bytearray()
        self.uart_incoming = deque()
        self.config = []
        self.uart_setup = []
        self.sync = sync
        self.sync_reads = 0
        self.uart_credit = None
        self.entries = {}
        if pipe is None:
            self.cpu.mem_map(ROM, 0x1000)
            self.cpu.mem_map(0x40008000, 0x1000)
            self.cpu.mem_map(0x4000a000, 0x1000)
            self.cpu.mem_map(0xe000e000, 0x1000)
            self.cpu.mem_write(VTOR, pack("<I", 0x20000000))
            self.pipe.service(0xd944, instruction_limit=500_000)  # Copy stock SRAM tables.
        for index, (api, offsets) in enumerate(ROM_SLOTS.items()):
            table = ROM + 0x100 * (index + 1)
            self.cpu.mem_write(ROM + api, pack("<I", table))
            for offset in offsets:
                entry = ROM + 0x800 + 2 * len(self.entries)
                self.entries[entry] = (api, offset)
                self.cpu.mem_write(table + offset, pack("<I", entry | 1))
                self.cpu.mem_write(entry, b"\x70\x47")  # bx lr
        self.cpu.hook_add(UC_HOOK_CODE, self.rom_io, begin=ROM + 0x800, end=entry)
        self.pipe.service(0xc910)  # Activate the UART selected by those tables.

    def rom_io(self, cpu, address, _size, _context):
        operation = self.entries[address]
        if operation in UART_SETUP_ARGS:
            registers = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
            arguments = tuple(cpu.reg_read(reg) for reg in registers[:UART_SETUP_ARGS[operation]])
            self.uart_setup.append((operation, *arguments))
        if operation == (0x44, 0x60):
            cpu.reg_write(UC_ARM_REG_R0, 80_000_000)
        elif operation in ((0x14, 0x30), (0x14, 0x3c)):
            assert cpu.reg_read(UC_ARM_REG_R0) == UART_BASE
            if operation[1] == 0x30:
                cpu.reg_write(UC_ARM_REG_R0, int(self.uart_credit != 0))
            else:
                self.wire.append(cpu.reg_read(UC_ARM_REG_R1))
                if self.uart_credit is not None:
                    self.uart_credit -= 1
        elif operation in ((0x14, 0x2c), (0x14, 0x34), (0x14, 0x4c)):
            assert cpu.reg_read(UC_ARM_REG_R0) == UART_BASE
            if operation[1] == 0x4c:
                result = 0x40 if self.uart_incoming else 0
            elif operation[1] == 0x2c:
                result = int(bool(self.uart_incoming))
            else:
                result = self.uart_incoming.popleft()
            cpu.reg_write(UC_ARM_REG_R0, result)
        elif operation == (0x18, 0x04):
            port, clock, protocol, mode = (cpu.reg_read(reg) for reg in
                                          (UC_ARM_REG_R0, UC_ARM_REG_R1,
                                           UC_ARM_REG_R2, UC_ARM_REG_R3))
            self.config.append((port, clock, protocol, mode))
        elif operation == (0x18, 0x28):
            cpu.reg_write(UC_ARM_REG_R0, 0)  # Empty SSI FIFO.
        elif operation == (0x20, 0x2c):
            assert (cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_R1)) == SYNC_PIN
            self.sync_reads += 1
            high = self.sync == "high" or (self.sync == "toggle" and self.sync_reads % 2)
            cpu.reg_write(UC_ARM_REG_R0, SYNC_PIN[1] if high else 0)

    def feed(self, message, source):
        if source == 2:
            self.uart_incoming.extend(message)
            self.pipe.service(0xc86a)  # Stock IRQ fills the receive queue.
            assert not self.uart_incoming
            self.pipe.service(0xb97e)  # Stock scheduler drains UART1 into the parser.
            return
        self.cpu.mem_write(PARSER_STATE, bytes(16))
        for byte in message:
            self.cpu.reg_write(UC_ARM_REG_R0, PARSER_STATE)
            self.cpu.reg_write(UC_ARM_REG_R1, byte)
            self.cpu.reg_write(UC_ARM_REG_R2, source)
            self.pipe.service(0xb6b8)

    def configure_bridge(self, mode):
        self.cpu.mem_write(BRIDGE_MODE, bytes([mode]))
        self.pipe.service(0x84c8)
        return word(self.cpu, CALLBACK_SLOT)


def test_uart_setup(stock):
    link = AudioLink(stock)
    assert link.uart_setup == [
        ((0x20, 0x68), 0x00021002),           # Port C pin 4, function 2.
        ((0x20, 0x54), 0x40006000, 0x10),
        ((0x20, 0x68), 0x00021402),           # Port C pin 5, function 2.
        ((0x20, 0x54), 0x40006000, 0x20),
        ((0x14, 0x14), UART_BASE, 80_000_000, 31_250, 0x60),
    ]
    assert word(link.cpu, UART_STATE + 0x30) == UART_BASE
    assert word(link.cpu, UART_STATE + 0x34) == UART_VECTOR
    assert word(link.cpu, 0x20000000 + 4 * UART_VECTOR) == 0xc86b
    print("Native startup initialized UART1 on PC4/PC5, 31,250 baud, 8N1.")
    link.feed(b"\xb0\x70", source=2)
    assert not link.wire and read(link.cpu, USB, 1) == b"\x00"
    link.feed(b"\0", source=2)
    assert link.wire == b"\xb6\x70\x7f" and read(link.cpu, USB, 1) == b"\x01"
    print("Two stock receive IRQs and the native poller assembled the exact Standalone handshake.")


def test_factory_service_commands(stock):
    # Observe native replies without modeling the host MIDI driver.
    link = AudioLink(stock)
    cpu = link.cpu
    replies = []

    def usb_reply(cpu, _address, _size, _context):
        start = cpu.reg_read(UC_ARM_REG_R0)
        length = cpu.reg_read(UC_ARM_REG_R1)
        replies.append(read(cpu, start, length))

    cpu.hook_add(UC_HOOK_CODE, usb_reply, begin=0xb50c, end=0xb50c)
    cpu.mem_write(0x20002a32, pack("<2H", 0x1700, 0x2700))
    cpu.mem_write(CALLBACK_SLOT, pack("<I", 0x8101))

    request = bytes.fromhex("f0 42 40 00 01 28 00 1d 1a 00 f7")
    for status in (0, 1, 2, 4, 8, 16, 0x1f):
        cpu.mem_write(0x20002401, bytes([status]))
        link.feed(request, source=1)
        expected = bytes.fromhex("f0 42 40 00 01 28 00 5d 4a") + bytes([status, 0xf7])
        assert replies == [expected]
        replies.clear()
        assert not link.wire
    print("The factory MIDI query reports existing self-test bits without sending a routing command.")

    cases = (
        (2, "b7 76 7f b8 76 00", 0x1700, 0),
        (3, "b7 76 7f b8 76 7f", 0x1700, 0x2700),
        (4, "b6 77 7f b7 76 7f b8 76 7f", 0x1700, 0x2700),
    )
    for subcommand, serial, gain_a, gain_b in cases:
        link.wire.clear()
        link.feed(bytes.fromhex("f0 42 22 22 05") + bytes([subcommand, 0x7f, 0xf7]), source=1)
        expected = bytes.fromhex("f0 42 22 00 01 28 05") + bytes([subcommand, 0x7f, 0, 0xf7])
        assert replies == [expected]
        replies.clear()
        assert link.wire == bytes.fromhex(serial)
        assert read(cpu, 0x20002a42, 2) == pack("<H", gain_a)
        assert read(cpu, 0x20002a52, 2) == pack("<H", gain_b)
        assert word(cpu, CALLBACK_SLOT) == 0x8101
    print("Factory audio service controls change gain and send B6 77 / B7 76 / B8 76.")
    print("They retain the MCU callback. The audio-side response was not modeled.")


def test(stock):
    baseline_settings = {}
    for ui, bridge, effect_return in product((0, 1), repeat=3):
        link = AudioLink(stock)
        link.cpu.mem_write(BOOT_PINS, pack("<I", ui << 3))
        link.pipe.service(0x77b8)  # Apply the factory control table for this mode.
        link.cpu.mem_write(MODE, bytes([ui]))
        link.cpu.mem_write(MODE + 0x0c, bytes([effect_return]))
        link.feed(b"\xb0\x70\x00", source=2)
        assert link.wire == bytes([0xb6, 0x70, 0x00 if ui else 0x7f])
        assert read(link.cpu, USB, 1) == b"\x01"
        # The normal panel refresh dispatches to 0x736c for Controller.
        link.pipe.service(0x736c if ui else 0x7354)
        source_messages = [link.wire[i:i + 3] for i in range(3, len(link.wire), 3)
                           if link.wire[i:i + 2] == b"\xb6\x71"]
        assert source_messages == ([bytes([0xb6, 0x71, effect_return ^ 1])] if ui else [])
        assert link.configure_bridge(bridge) == (0x80f1 if bridge else 0x8101)
        assert tuple(settings[0] for settings in link.config) == SSI_PORTS
        assert link.sync_reads >= 2
        assert baseline_settings.setdefault(bridge, link.config) == link.config
        assert read(link.cpu, MODE, 1) == bytes([ui])
    print("Eight stock combinations: UI selects B6 70, Audio Return selects B6 71, bridge mode selects the DMA callback.")
    print("SSI configuration at the ROM boundary:", baseline_settings)

    link = AudioLink(stock)
    for message in (b"\xb0\x70\x00", b"\xb6\x71\x00"):
        link.feed(message, source=1)  # USB-MIDI source ID used by the factory poller.
        assert not link.wire and read(link.cpu, USB, 1) == b"\x00"
    print("Factory USB-MIDI input does not perform the audio-board mode handshake.")

    link = AudioLink(stock)
    cpu = link.cpu

    def controller_reply(cpu, _address, _size, _context):
        cpu.reg_write(UC_ARM_REG_R0, 0)

    # Alter only the reply value in the emulator. Send through both stock UART queues.
    cpu.hook_add(UC_HOOK_CODE, controller_reply, begin=0xb890, end=0xb890)
    link.feed(b"\xb0\x70\x00", source=2)
    link.uart_credit = 1
    cpu.reg_write(UC_ARM_REG_R0, 0x71)
    cpu.reg_write(UC_ARM_REG_R1, 0)
    link.pipe.service(0x5d66)  # Native sender for the wet return command.
    assert link.wire == b"\xb6\x70\x00\xb6"
    assert read(cpu, UART_QUEUE, 4) == pack("<2H", 4, 6)
    link.uart_credit = None
    for register, value in ((UC_ARM_REG_R0, UART_BASE), (UC_ARM_REG_R1, UART_VECTOR),
                            (UC_ARM_REG_R2, UART_QUEUE)):
        cpu.reg_write(register, value)
    link.pipe.service(0xc7b6)  # Run the same stock drain routine used by the interrupt path.
    assert link.wire == b"\xb6\x70\x00\xb6\x71\x00"
    assert link.configure_bridge(0) == 0x8101
    assert read(cpu, MODE, 1) == b"\x00"
    print("Controller identity plus wet return can be emitted with the Standalone UI and DMA callback.")
    print("The real UART enqueue/drain preserved byte order across simulated FIFO backpressure.")

    for level, loop in (("low", (0x8484, 0x8490)), ("high", (0x8492, 0x849e))):
        stalled = AudioLink(stock, sync=level)
        try:
            stalled.configure_bridge(0)
        except AssertionError:
            pc = stalled.cpu.reg_read(UC_ARM_REG_PC)
            assert loop[0] <= pc <= loop[1] or stalled.entries.get(pc) == (0x20, 0x2c), hex(pc)
            assert stalled.sync_reads > 500
        else:
            raise AssertionError("Factory SSI restart unexpectedly completed without frame-sync edges")
    print("Holding frame sync high or low prevents the stock SSI restart from finishing in the model.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vsb", type=Path)
    args = parser.parse_args()
    image = args.vsb.read_bytes()
    assert sha256(image).hexdigest() == VSB_SHA
    test_uart_setup(image[256:])
    test(image[256:])
    test_factory_service_commands(image[256:])
