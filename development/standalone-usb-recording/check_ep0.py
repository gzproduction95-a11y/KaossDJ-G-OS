"""Exercise the 1.06 USB control state machine with a simulated EP0 FIFO."""

import argparse
from collections import deque
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R1, UC_ARM_REG_SP

from check_recording import MODE, RAM, RATE_REQUEST, STATE, USB_SETUP, VSB_SHA, fixture, read
from capture_profile import APP_ADDRESS, CONFIG_ADDRESS, HOST_RECORD_INTERFACE, capture_configuration, record_alternate

USB_BASE = 0x40050000
FIFO0 = 0x20
CSR0 = 0x102
COUNT0 = 0x108
RX_READY = 0x01
TX_READY = 0x02
STALL_SENT = 0x04
DATA_END = 0x08
SEND_STALL = 0x20
CLEAR_RX_READY = 0x40
SERVICE_EP0 = 0x8ea4
SRAM_SIZE = 0x6000
RETURN = 0x10000  # Unicorn's stop PC; no instruction is fetched there.
FACTORY_CONFIGURATION_POINTER = 0xf940
PROFILE_BUFFER = RAM + 0x5100  # Synthetic allocation for this test.
CONFIGURED = RAM + 0x4338
RECORD_ALTERNATE = RAM + 0x4348
SETUP_DISPATCH = 0xae40
STALL_EP0 = 0x8bd6
GET_INTERFACE_REPLY = 0xaae6


def request(kind, code, value=0, index=0, length=0):
    return pack("<BBHHH", kind, code, value, index, length)


class ControlPipe:
    def __init__(self, firmware, *, boot=None):
        self.cpu = fixture(firmware, None)
        if boot is not None:
            assert len(boot) == APP_ADDRESS
            self.cpu.mem_map(0,len(boot))
            self.cpu.mem_write(0,boot)
        self.cpu.mem_unmap(RAM + SRAM_SIZE, 0x8000 - SRAM_SIZE)
        self.cpu.mem_map(0x400ff000, 0x1000)  # Peripheral aperture used by stock setup code.
        self.cpu.mmio_map(USB_BASE, 0x1000, self.read_register, None, self.write_register, None)
        self.registers = bytearray(0x1000)
        self.incoming = deque()
        self.send_buffer = bytearray()
        self.packets = []
        self.csr = 0
        self.finished = False
        self.stalled = False

    def read_register(self, _cpu, offset, size, _context):
        if offset == CSR0:
            return self.csr
        if offset == COUNT0:
            return len(self.incoming)
        if offset == FIFO0:
            assert size == 1 and self.incoming
            return self.incoming.popleft()
        return int.from_bytes(self.registers[offset:offset + size], "little")

    def write_register(self, _cpu, offset, size, value, _context):
        if offset == FIFO0:
            assert size == 1
            self.send_buffer.append(value)
        elif offset == CSR0:
            assert size == 1
            if value & CLEAR_RX_READY:
                assert not self.incoming
                self.csr &= ~RX_READY
            if value & TX_READY:
                assert len(self.send_buffer) <= 64
                self.packets.append(bytes(self.send_buffer))
                self.send_buffer.clear()
                self.csr |= TX_READY
            self.finished |= bool(value & DATA_END)
            self.stalled |= bool(value & SEND_STALL)
        else:
            self.registers[offset:offset + size] = value.to_bytes(size, "little")

    def service(self, entry=SERVICE_EP0, *, instruction_limit=40_000):
        self.cpu.reg_write(UC_ARM_REG_SP, RAM + SRAM_SIZE - 8)
        self.cpu.reg_write(UC_ARM_REG_LR, RETURN | 1)
        self.cpu.emu_start(entry | 1, RETURN, timeout=1_000_000, count=instruction_limit)
        assert self.cpu.reg_read(UC_ARM_REG_PC) == RETURN

    def transfer(self, setup):
        assert len(setup) == 8 and not self.incoming and not self.send_buffer
        self.packets.clear()
        self.finished = self.stalled = False
        self.incoming.extend(setup)
        self.csr = RX_READY
        self.service()
        assert not self.incoming

        # Supply an IN completion interrupt for each packet queued by firmware.
        for _ in range(16):
            if self.stalled:
                self.csr = STALL_SENT
                self.service()
                return None
            if self.finished:
                self.csr = 0
                self.service()
                return b"".join(self.packets)
            assert self.csr & TX_READY, f"No response for {setup.hex()}"
            self.csr = 0
            self.service()
        raise AssertionError(f"EP0 transfer did not finish: {setup.hex()}")


def enumerate_device(pipe, configuration):
    partial = pipe.transfer(request(0x80, 6, 0x0100, length=8))
    assert partial == b"\x12\x01\x10\x01\x00\x00\x00\x40", partial
    assert pipe.transfer(request(0, 5, 7)) == b""
    assert pipe.registers[0] == 7
    device = pipe.transfer(request(0x80, 6, 0x0100, length=18))
    assert device[:8] == partial and unpack("<HH", device[8:12]) == (0x0944, 0x0301)
    assert pipe.transfer(request(0x80, 6, 0x0200, length=9)) == configuration[:9]
    assert pipe.transfer(request(0x80, 6, 0x0200, length=len(configuration))) == configuration
    expected_sizes = [min(64, len(configuration) - i) for i in range(0, len(configuration), 64)]
    assert [len(packet) for packet in pipe.packets] == expected_sizes
    assert pipe.transfer(request(0x80, 8, length=1)) == b"\0"
    assert pipe.transfer(request(0, 9, 1)) == b""
    assert pipe.transfer(request(0x80, 8, length=1)) == b"\1"


def install_lab_profile(cpu, configuration):
    # Run the original descriptor responder with a lab-only table pointer.
    cpu.mem_write(PROFILE_BUFFER, configuration)
    cpu.mem_write(FACTORY_CONFIGURATION_POINTER, pack("<I", PROFILE_BUFFER))

    def route_interface(_cpu, _address, _size, _user_data):
        setup = read(cpu, USB_SETUP, 8)
        kind, code, value, index, length = unpack("<BBHHH", setup)
        if kind & 0x60 or code not in (10, 11):
            return
        if read(cpu, CONFIGURED, 1) != b"\1":
            cpu.reg_write(UC_ARM_REG_PC, STALL_EP0 | 1)
            return
        if code == 11:
            mapped = record_alternate(setup)
            if mapped is not None:
                cpu.mem_write(USB_SETUP, mapped)
                return
            if setup == request(0x01, 11, 0, 0):
                return
        elif kind == 0x81 and value == 0 and index in (0, HOST_RECORD_INTERFACE) and length == 1:
            return
        cpu.reg_write(UC_ARM_REG_PC, STALL_EP0 | 1)

    def reply_alternate(_cpu, _address, _size, _user_data):
        # Stock GET_INTERFACE sets the response byte to zero for every interface.
        if read(cpu, USB_SETUP + 4, 2) == pack("<H", HOST_RECORD_INTERFACE):
            cpu.mem_write(cpu.reg_read(UC_ARM_REG_R1), read(cpu, RECORD_ALTERNATE, 1))

    cpu.hook_add(UC_HOOK_CODE, route_interface, begin=SETUP_DISPATCH, end=SETUP_DISPATCH)
    cpu.hook_add(UC_HOOK_CODE, reply_alternate, begin=GET_INTERFACE_REPLY, end=GET_INTERFACE_REPLY)


def test(firmware, candidate):
    pipe = ControlPipe(firmware)
    stock_length = int.from_bytes(read(pipe.cpu, CONFIG_ADDRESS + 2, 2), "little")
    expected = read(pipe.cpu, CONFIG_ADDRESS, stock_length)
    if candidate:
        expected = capture_configuration(firmware)
        install_lab_profile(pipe.cpu, expected)
    enumerate_device(pipe, expected)

    interface = HOST_RECORD_INTERFACE if candidate else 2
    query_alternate = request(0x81, 10, index=interface, length=1)
    assert pipe.transfer(query_alternate) == b"\0"
    assert pipe.transfer(request(0x01, 11, 1, interface)) == b""
    assert read(pipe.cpu, STATE + 8, 2) == b"\0\1", "Capture start must leave playback inactive"
    assert read(pipe.cpu, MODE, 1) == read(pipe.cpu, RATE_REQUEST, 1) == b"\0"
    assert pipe.transfer(query_alternate) == bytes([candidate])
    if candidate:
        assert pipe.transfer(request(0x01, 11, 2, interface)) is None  # 48 kHz absent from the profile.
        assert pipe.transfer(request(0x01, 11, 1, 2)) is None  # Factory-only interface.
        assert pipe.transfer(request(0x01, 11, 1, interface, length=1)) is None
        assert read(pipe.cpu, STATE + 8, 2) == b"\0\1"
        assert read(pipe.cpu, RATE_REQUEST, 1) == b"\0"
    assert pipe.transfer(request(0x01, 11, 0, interface)) == b""
    assert read(pipe.cpu, STATE + 8, 2) == b"\0\0"
    assert pipe.transfer(query_alternate) == b"\0"
    print(f"EP0 returned {len(expected)} bytes in control packets, then capture opened and closed without playback.")
    if candidate:
        print("Lab profile follows alt 0/1 on GET_INTERFACE and rejects 48 kHz and unadvertised interfaces.")
    else:
        print("Stock GET_INTERFACE returned zero even with capture active.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vsb", type=Path)
    parser.add_argument("--candidate", action="store_true")
    args = parser.parse_args()
    vsb = args.vsb.read_bytes()
    assert sha256(vsb).hexdigest() == VSB_SHA
    test(vsb[256:], args.candidate)
