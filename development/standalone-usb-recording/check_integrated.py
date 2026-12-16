"""Run Thumb integration branches against stock 1.06 in a modeled device."""

from hashlib import sha256
from pathlib import Path
from struct import pack, unpack
import argparse

from unicorn import UC_ERR_EXCEPTION, UC_ERR_INSN_INVALID, UC_HOOK_CODE, UcError
from unicorn.arm_const import (
    UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
    UC_ARM_REG_R4, UC_ARM_REG_R8, UC_ARM_REG_SP,
)

from check_ep0 import ControlPipe, SERVICE_EP0, enumerate_device, request
from check_recording import (
    BLOCK, GAIN, INPUT, MODE, OUTPUT, PACKET_READ_INDEX, PACKET_WRITE_INDEX,
    RATE_REQUEST, RECORD_QUEUE, STATE, USB, VSB_SHA, packet_index, read,
    return_from_boundary, stereo,
)
from capture_profile import APP_ADDRESS, CONFIG_ADDRESS, capture_configuration
from firmware_layout import (
    FLASH_CALLBACK, TABLE_BYTES, TABLE_COPY, TABLE_COPY_RESUME, TABLE_RELOCATED, build_application,
)

DMA_TABLE = 0x20002000
USB_TX_DMA = DMA_TABLE + 28 * 16
USB_TX_FIFO = 0x4005002c
BOOT_PINS = 0x20002b28
UPDATE_ENTRY_PAGE = 0xc800  # Native application-side IPL request lives on this 1 KiB page.
USB_START = 0xca04
USB_WAIT = 0xca1a
USB_RESUME = 0xca22
GPIO_ROM = 0x01000020
USB_POWER = 1
SOFT_CONNECT = 0x40
SYSCTL = 0x400fe000
USB_INTERRUPT = 0x8fbc
USB_TX_STATUS = 0x02
USB_BUS_STATUS = 0x0a
USB_RESET = 0x04
USB_SOF = 0x08
EP3_CSR = 0x132
DMA_CHANNEL_ENABLE = 0x400ff028


class StartupPipe(ControlPipe):
    def read_register(self, cpu, offset, size, context):
        result = super().read_register(cpu, offset, size, context)
        if offset in (USB_TX_STATUS, USB_BUS_STATUS):
            self.registers[offset:offset + size] = bytes(size)
        return result

    def service(self, entry=SERVICE_EP0):
        if entry == SERVICE_EP0:
            assert self.registers[USB_POWER] & SOFT_CONNECT
            self.interrupt(endpoint_tx_status=1)
        else:
            super().service(entry)

    def interrupt(self, bus_status=0, endpoint_tx_status=0):
        self.registers[USB_BUS_STATUS] = bus_status
        self.registers[USB_TX_STATUS] = endpoint_tx_status
        super().service(USB_INTERRUPT)


def read_sysctl_bit(cpu, offset, size, _context):
    assert size == 4
    address, bit = divmod(offset // 4, 8)
    return (read(cpu, SYSCTL + address, 1)[0] >> bit) & 1


def write_sysctl_bit(cpu, offset, size, value, _context):
    assert size == 4
    address, bit = divmod(offset // 4, 8)
    address += SYSCTL
    mask = 1 << bit
    cpu.mem_write(address, bytes([(read(cpu, address, 1)[0] & ~mask) | ((value & 1) << bit)]))


def start_usb(pipe, controller, expected, *, setup_peripherals=None):
    cpu = pipe.cpu
    # Only the GPIO ROM call is stubbed. Use the startup firmware's own USB code.
    cpu.mem_map(0x01000000, 0x1000)
    table = 0x01000200
    configure_pins = 0x01000300
    cpu.mem_write(GPIO_ROM, pack("<I", table))
    cpu.mem_write(table + 0x70, pack("<I", configure_pins | 1))
    cpu.mem_write(configure_pins, b"\x70\x47")
    interrupt_api = 0x01000400
    return_from_rom = 0x01000500
    cpu.mem_write(0x01000048, pack("<I", interrupt_api))
    cpu.mem_write(interrupt_api + 4, pack("<II", return_from_rom | 1, return_from_rom | 1))
    cpu.mem_write(return_from_rom, b"\x70\x47")
    cpu.mem_map(SYSCTL, 0x1000)
    cpu.mmio_map(0x43fc0000, 0x20000, read_sysctl_bit, None, write_sysctl_bit, None)
    cpu.mem_map(0xe000e000, 0x1000)
    # The application has already relocated its interrupt table at this point.
    cpu.mem_write(0xe000ed08, pack("<I", 0x20000000))
    pins = []

    def record_gpio_call(cpu, _address, _size, _data):
        pins.append((cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_R1)))

    cpu.hook_add(UC_HOOK_CODE, record_gpio_call, begin=configure_pins, end=configure_pins)
    cpu.mem_write(BOOT_PINS, pack("<I", 8 if controller else 0))
    cpu.reg_write(UC_ARM_REG_R4, GPIO_ROM)
    cpu.reg_write(UC_ARM_REG_SP, 0x20005ff8)
    if setup_peripherals is not None:
        setup_peripherals(cpu)
    cpu.emu_start(USB_START | 1, USB_WAIT if expected else USB_RESUME,
                  count=20_000 if setup_peripherals is None else 300_000)
    assert bool(pipe.registers[USB_POWER] & SOFT_CONNECT) == expected
    assert cpu.reg_read(UC_ARM_REG_PC) == (USB_WAIT if expected else USB_RESUME)
    assert pins == ([(0x4003d000, 3)] if expected else [])
    assert read(cpu, MODE, 1) == b"\0", "UI mode is not initialized yet"


def finish_usb_startup(pipe, host_configured):
    cpu = pipe.cpu
    waits = []

    def shorten_delay(cpu, _address, _size, _data):
        waits.append(1)
        cpu.reg_write(UC_ARM_REG_R0, 1)  # Keep the stock retry count, shorten each busy wait.

    hook = cpu.hook_add(UC_HOOK_CODE, shorten_delay, begin=0xe43c, end=0xe43c)
    try:
        cpu.emu_start(USB_WAIT | 1, USB_RESUME, count=10_000)
    finally:
        cpu.hook_del(hook)
    assert cpu.reg_read(UC_ARM_REG_PC) == USB_RESUME
    assert len(waits) == (0 if host_configured else 299)


def test_update_entry(firmware, candidate):
    offset = UPDATE_ENTRY_PAGE - APP_ADDRESS
    assert candidate[offset:offset + 0x400] == firmware[offset:offset + 0x400]
    # Interrupt after erasing the page that contains both the USB startup hook and
    # the earlier stock helper at 0xd73c. Keep the IPL entry page itself intact.
    interrupted = bytearray(candidate)
    helper_offset = 0xd400 - APP_ADDRESS
    interrupted[helper_offset:helper_offset + 0x400] = b"\xff" * 0x400
    for application, expected_handoff in ((firmware, True), (candidate, True), (bytes(interrupted), False)):
        pipe = ControlPipe(application)
        cpu = pipe.cpu
        keys = 0
        for key in (0x2b, 0x5a, 0x1b):  # A, B, Touch Pad Mode
            cpu.reg_write(UC_ARM_REG_R0, key)
            pipe.service(0x9f32)
            mask = cpu.reg_read(UC_ARM_REG_R0)
            assert mask and mask & (mask - 1) == 0
            keys |= mask
        assert bin(keys).count("1") == 3
        cpu.mem_map(0x01000000, 0x1000)
        sysctl_api = 0x01000400
        gpio_api = 0x01000600
        return_from_rom = 0x01000700
        reset = 0x01000500
        cpu.mem_write(GPIO_ROM, pack("<I", gpio_api))
        cpu.mem_write(gpio_api + 0x2c, pack("<I", return_from_rom | 1))
        cpu.mem_write(gpio_api + 0x38, pack("<I", return_from_rom | 1))
        cpu.mem_write(0x01000044, pack("<I", sysctl_api))
        cpu.mem_write(sysctl_api + 0x18, pack("<I", return_from_rom | 1))
        cpu.mem_write(sysctl_api + 0x4c, pack("<I", reset | 1))
        cpu.mem_write(return_from_rom, b"\x00\x20\x70\x47")  # Return zero from the ROM hardware calls.
        cpu.mem_write(0x20001ba8, pack("<I", keys))  # Already-scanned panel keys.
        state = 0x20001b9f
        cpu.mem_write(state, b"\x01\x01")
        cpu.mem_write(state + 0x46, b"\xb1\x23")
        cpu.mem_write(state + 0x29, b"\xd4\x56")
        cpu.reg_write(UC_ARM_REG_R4, GPIO_ROM)
        cpu.reg_write(UC_ARM_REG_SP, 0x20005ff8)
        try:
            cpu.emu_start(0xc9b3, reset, count=2_000)
        except UcError as error:
            assert not expected_handoff and error.errno in (UC_ERR_INSN_INVALID, UC_ERR_EXCEPTION)
            assert cpu.reg_read(UC_ARM_REG_PC) == 0xd73c
        else:
            assert expected_handoff and cpu.reg_read(UC_ARM_REG_PC) == reset
            assert read(cpu, 0x20002400, 1) == b"\x01"
            assert read(cpu, 0x2000026c, 4) == pack("<HH", 0xb123, 0xd456)
    print("Stock and candidate pass the IPL key check, write the two handoff words and request reset.")
    print("With page 0xd400 erased, the app faults at 0xd73c before checking the keys, despite an intact IPL entry page.")


def test_mode_callers(firmware, candidate):
    for application in (firmware, candidate):
        cpu = ControlPipe(application).cpu
        # These are the other native call sites of the latched switch reader.
        for site in (0x77ee, 0x9bfe, 0x9cc8):
            for pins in (0xa5a500f7, 0xa5a500ff):
                cpu.mem_write(BOOT_PINS, pack("<I", pins))
                cpu.emu_start(site | 1, site + 4, count=20)
                assert cpu.reg_read(UC_ARM_REG_PC) == site + 4
                assert cpu.reg_read(UC_ARM_REG_R0) == (pins >> 3) & 1
                assert read(cpu, BOOT_PINS, 4) == pack("<I", pins)
    print("All three other mode-switch callers returned the original mode.")


def board_ready(pipe, reply):
    # Feed the stock message parser at its byte-input boundary for the internal UART.
    cpu = pipe.cpu
    parser_state = 0x20005100
    messages = []

    def send_to_board(cpu, address, size, data):
        messages.append(read(cpu, cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_R1)))
        return_from_boundary(cpu, address, size, data)

    hook = cpu.hook_add(UC_HOOK_CODE, send_to_board, begin=0xc7a2, end=0xc7a2)
    try:
        for value in (0xb0, 0x70, 0x00):
            cpu.reg_write(UC_ARM_REG_R0, parser_state)
            cpu.reg_write(UC_ARM_REG_R1, value)
            cpu.reg_write(UC_ARM_REG_R2, 2)
            pipe.service(0xb6b8)
    finally:
        cpu.hook_del(hook)
    assert messages == [bytes((0xb6, 0x70, reply))]
    assert read(cpu, USB, 1) == b"\1"


def audio_tick(pipe, entry, pcm=BLOCK):
    pipe.cpu.mem_write(INPUT, pcm)
    pipe.service(entry)
    return read(pipe.cpu, OUTPUT, len(BLOCK))


def test_control_table(firmware, candidate):
    start = TABLE_RELOCATED - APP_ADDRESS
    original_table = firmware[start:start + TABLE_BYTES]
    destination = 0x20003b5e  # Stock r8 destination at 0x7988.
    for application in (firmware, candidate):
        cpu = ControlPipe(application).cpu
        cpu.mem_write(destination - 1, b"\xac" * (TABLE_BYTES + 2))
        cpu.reg_write(UC_ARM_REG_SP, 0x20005ff8)
        cpu.reg_write(UC_ARM_REG_R8, destination)
        cpu.reg_write(UC_ARM_REG_R4, 0)
        cpu.emu_start(TABLE_COPY | 1, TABLE_COPY_RESUME, count=10_000)
        assert cpu.reg_read(UC_ARM_REG_PC) == TABLE_COPY_RESUME
        assert read(cpu, destination - 1, TABLE_BYTES + 2) == b"\xac" + original_table + b"\xac"
    print("Original and compact control tables match across all 133 entries at the native call site.")


def read_dma_packet(pipe):
    cpu = pipe.cpu
    if packet_index(cpu, PACKET_READ_INDEX) == packet_index(cpu, PACKET_WRITE_INDEX):
        return None
    # The host finished the previous IN transaction, clearing TXRDY before this SOF.
    pipe.registers[EP3_CSR] &= ~1
    cpu.mem_write(DMA_CHANNEL_ENABLE, bytes(4))
    pipe.interrupt(bus_status=USB_SOF)
    assert int.from_bytes(read(cpu, DMA_CHANNEL_ENABLE, 4), "little") & (1 << 28)
    source_end, destination, control = unpack("<III", read(cpu, USB_TX_DMA, 12))
    assert destination == USB_TX_FIFO and control & 7 == 2
    assert control >> 24 == 0xc0, "Expected byte source increments and a fixed FIFO address"
    length = ((control >> 4) & 0x3ff) + 1
    packet = read(cpu, source_end - length + 1, length)
    before = packet_index(cpu, PACKET_READ_INDEX)
    pipe.service(0x8ac4)  # The modeled peripheral now signals DMA completion.
    assert packet_index(cpu, PACKET_READ_INDEX) == (before + 1) % 3
    return packet


def controller_packets(pipe):
    # Exercise the physical mode latch even if the UI mode byte is still zero.
    pipe.cpu.mem_write(MODE, b"\0")
    pipe.cpu.mem_write(0x20002ad3, b"\1")  # Audio-ready value returned by 0xbddc.
    packets = []
    for _ in range(90):
        audio_tick(pipe, 0x80f0)
        packet = read_dma_packet(pipe)
        if packet is not None:
            packets.append(packet)
            if len(packets) == 4:
                break
    assert len(packets) == 4, "Controller did not send four packets"
    return packets


def test(firmware, *, master_return=False, capture_before_gain=False, capture_ssi0=False,
         capture_48khz=False, late_master_return=False, ready_master_return=False,
         observe_master_return=False):
    original = StartupPipe(firmware)
    start_usb(original, controller=False, expected=False)
    original_controller = StartupPipe(firmware)
    start_usb(original_controller, controller=True, expected=True)
    size = int.from_bytes(read(original_controller.cpu, CONFIG_ADDRESS + 2, 2), "little")
    controller_profile = read(original_controller.cpu, CONFIG_ADDRESS, size)
    original_controller.interrupt(bus_status=USB_RESET)
    enumerate_device(original_controller, controller_profile)
    finish_usb_startup(original_controller, host_configured=True)

    candidate = build_application(firmware, master_return=master_return,
                                  capture_before_gain=capture_before_gain, capture_ssi0=capture_ssi0,
                                  capture_48khz=capture_48khz, late_master_return=late_master_return,
                                  ready_master_return=ready_master_return, observe_master_return=observe_master_return)
    profile = capture_configuration(firmware, stock_alternate=2 if capture_48khz else 1)
    test_update_entry(firmware, candidate)
    test_mode_callers(firmware, candidate)
    disconnected = StartupPipe(candidate)
    start_usb(disconnected, controller=False, expected=True)
    finish_usb_startup(disconnected, host_configured=False)
    disconnected.interrupt(bus_status=USB_RESET)
    enumerate_device(disconnected, profile)

    pipe = StartupPipe(candidate)
    cpu = pipe.cpu
    start_usb(pipe, controller=False, expected=True)
    pipe.interrupt(bus_status=USB_RESET)
    enumerate_device(pipe, profile)
    finish_usb_startup(pipe, host_configured=True)
    if observe_master_return:
        assert pipe.transfer(request(0xc0, 0xa2, length=1)) == b"\0"
    print("Standalone USB startup and enumeration passed with the host present and with late attachment.")
    test_control_table(firmware, candidate)
    if capture_before_gain:
        cpu.mem_write(GAIN + 2, pack("<hh", 4096, 2048))
    alternative = request(0x81, 10, index=1, length=1)
    baseline = audio_tick(pipe, 0x8100)
    if capture_before_gain:
        assert stereo(baseline) != stereo(BLOCK), "Need non-unity local gain for this comparison"
    assert pipe.transfer(alternative) == b"\0"
    assert pipe.transfer(request(1, 11, 1, 1)) == b""
    assert pipe.transfer(alternative) == b"\1"
    if observe_master_return:
        assert pipe.transfer(request(0xc0, 0xa2, length=1)) == b"\0"
        assert pipe.transfer(alternative) == b"\1"
    assert pipe.transfer(request(1, 11, 2, 1)) is None
    assert pipe.transfer(request(1, 11, 1, 2)) is None
    assert read(cpu, STATE + 8, 2) == b"\0\1"
    assert read(cpu, MODE, 1) == b"\0"
    assert read(cpu, RATE_REQUEST, 1) == bytes([capture_48khz])
    if capture_48khz:
        # Model the independent board already supplying 48 kHz audio. The request
        # above alone does not prove that the downstream clock has changed.
        cpu.mem_write(RATE_REQUEST - 1, b"\x01")
    callback = int.from_bytes(read(cpu, 0x86bc, 4), "little") & ~1
    assert callback == FLASH_CALLBACK
    assert audio_tick(pipe, callback) == baseline
    assert read(cpu, RECORD_QUEUE + 2, 1) == b"\0"
    board_ready(pipe, 0x7f)
    assert audio_tick(pipe, callback) == baseline
    assert read(cpu, RECORD_QUEUE + 2, 1) == b"\x04"
    assert read(cpu, 0x400ff008, 4) == pack("<I", DMA_TABLE)
    packets = []
    pair = int(capture_ssi0)
    expected = bytearray(stereo(BLOCK if capture_before_gain else baseline, pair))
    samples = unpack("<16i", BLOCK)
    for tick in range(1, 151):
        pcm = pack("<16i", *(sample + (tick << 8) for sample in samples))
        local_output = audio_tick(pipe, 0x8100, pcm)
        assert audio_tick(pipe, callback, pcm) == local_output
        expected.extend(stereo(pcm if capture_before_gain else local_output, pair))
        packet = read_dma_packet(pipe)
        if packet is not None:
            packets.append(packet)
        if len(packets) == 10:
            break
    packet_frames = [len(packet) // 6 for packet in packets]
    assert packet_frames == ([48] * 10 if capture_48khz else [45] + [44] * 9), packet_frames
    capture = b"".join(packets)
    assert capture == expected[:len(capture)], "USB PCM did not match the requested capture point"
    assert pipe.transfer(request(1, 11, 0, 1)) == b""
    assert pipe.transfer(alternative) == b"\0"
    assert audio_tick(pipe, callback) == baseline
    assert read(cpu, RECORD_QUEUE + 2, 1) == b"\0"
    print("Thumb integration: USB configured, capture opened, original audio preserved, and capture stopped.")
    print(f"Stock EP3 transmit code queued ten DMA transfers with {sum(packet_frames)} matching stereo frames.")

    controller = StartupPipe(candidate)
    start_usb(controller, controller=True, expected=True)
    controller.interrupt(bus_status=USB_RESET)
    enumerate_device(controller, controller_profile)
    finish_usb_startup(controller, host_configured=True)
    if observe_master_return:
        assert controller.transfer(request(0xc0, 0xa2, length=1)) is None
    controller.cpu.mem_write(MODE, b"\1")
    board_ready(controller, 0)
    assert controller.transfer(request(1, 11, 1, 2)) == b""
    assert read(controller.cpu, STATE + 8, 2) == b"\0\1"
    assert audio_tick(controller, FLASH_CALLBACK) == audio_tick(controller, 0x8100)
    assert read(controller.cpu, RECORD_QUEUE + 2, 1) == b"\0"
    print("Controller control requests continued through the stock profile.")
    if capture_ssi0 or late_master_return or ready_master_return:
        original_controller.cpu.mem_write(MODE, b"\1")
        board_ready(original_controller, 0)
        assert original_controller.transfer(request(1, 11, 1, 2)) == b""
        stock_packets = controller_packets(original_controller)
        diagnostic_packets = controller_packets(controller)
        assert stock_packets == diagnostic_packets
        assert stereo(BLOCK) in b"".join(diagnostic_packets)
        print("Controller USB continued capturing the original stereo pair.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vsb", type=Path)
    parser.add_argument("--master-return", action="store_true")
    parser.add_argument("--capture-before-gain", action="store_true")
    parser.add_argument("--capture-ssi0", action="store_true",
                        help="Exercise the alternate stereo pair in Standalone")
    parser.add_argument("--capture-48khz", action="store_true")
    variants = parser.add_mutually_exclusive_group()
    variants.add_argument("--late-master-return", action="store_true")
    variants.add_argument("--ready-master-return", action="store_true")
    parser.add_argument("--observe-master-return", action="store_true")
    args = parser.parse_args()
    if args.capture_ssi0 and not args.capture_before_gain:
        parser.error("--capture-ssi0 requires --capture-before-gain")
    if (args.late_master_return or args.ready_master_return) and (
            args.master_return or args.capture_ssi0 or not (args.capture_before_gain and args.capture_48khz)):
        parser.error("The late and readiness-controlled variants require pre-gain 48 kHz SSI2 capture")
    if args.observe_master_return and not args.ready_master_return:
        parser.error("--observe-master-return requires --ready-master-return")
    vsb = args.vsb.read_bytes()
    assert sha256(vsb).hexdigest() == VSB_SHA
    test(vsb[256:], master_return=args.master_return, capture_before_gain=args.capture_before_gain,
         capture_ssi0=args.capture_ssi0, capture_48khz=args.capture_48khz,
         late_master_return=args.late_master_return, ready_master_return=args.ready_master_return,
         observe_master_return=args.observe_master_return)
