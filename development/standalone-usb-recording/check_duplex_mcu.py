"""Run the actual linked Standalone stage through native MCU test entry points."""
from argparse import ArgumentParser
from pathlib import Path
from struct import pack, unpack
from tempfile import TemporaryDirectory

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP

from build_duplex import build, GUARD_BASE, STACK_FLOOR
from capture_profile import duplex_configuration
from check_dsp_trace_observer import assemble
from check_ep0 import request
from check_integrated import (controller_packets, DMA_CHANNEL_ENABLE, DMA_TABLE, read_dma_packet, start_usb,
                              StartupPipe, USB_RESET)
from check_master_resident_startup import (AUTO_DELAY, CONTEXT, LOCAL_GUARD, STOCK, SUPERVISED_BASE,
                                          power_only, stage_peripherals)
from check_master_stage_loader import STAGE_SECTOR
from check_master_usb_session import POLL, Session, command
from check_recording import GAIN, INPUT, OUTPUT, RATE_REQUEST, STATE, read, stereo
from check_return_mode_matrix import word
from check_usb_timing import prepare_capture

CAPTURE_WAIT = CONTEXT + 48
PANEL_KEYS, STARTUP_KEYS = 0x20001ba4, 0x20001ba8
DISPLAY = 0x20002a00
RX_DMA, RX_DONE = 26, 1 << 26
RX_FIFO = 0x40050024
RX_STATUS, RX_CONTROL, RX_COUNT = 4, 0x116, 0x118
DMA_STATUS = 0x400ff504


def playback_packet(pipe, samples, *, published=True):
    cpu = pipe.cpu
    write = unpack('<H', read(cpu, 0x2000040a, 2))[0]
    pcm = b''.join((sample & 0xffffff).to_bytes(3, 'little') for sample in samples)
    pipe.registers[RX_CONTROL] |= 1
    pipe.registers[RX_COUNT:RX_COUNT+2] = pack('<H', len(pcm))
    pipe.registers[RX_STATUS:RX_STATUS+2] = pack('<H', 2)
    cpu.mem_write(DMA_CHANNEL_ENABLE, bytes(4))
    pipe.interrupt()
    pipe.registers[RX_STATUS:RX_STATUS+2] = bytes(2)
    assert word(cpu, DMA_CHANNEL_ENABLE) & RX_DONE
    source, end, flags = unpack('<3I', read(cpu, DMA_TABLE+RX_DMA*16, 12))
    assert source == RX_FIFO and end == 0x2000078c + write*588 + len(pcm)-1
    assert ((flags >> 4) & 0x3ff) + 1 == len(pcm)
    cpu.mem_write(end-len(pcm)+1, pcm)  # Model only the physical DMA transfer.
    cpu.mem_write(DMA_STATUS, pack('<I', RX_DONE))
    pipe.service(0xdd58)
    cpu.mem_write(DMA_STATUS, bytes(4))
    assert unpack('<H', read(cpu, 0x2000040a, 2))[0] == (write + int(published)) % 3


def test(vsb, target, payload, ipl, entries):
    stock = STOCK.read_bytes()[256:]
    profile = duplex_configuration(stock)
    current = Session(stock, vsb[256:], ipl, payload, delay=AUTO_DELAY, external_image=target, configuration=profile)
    cpu, pipe = current.cpu, current.pipe
    lowest_sp = 0x20006000

    def track_stack(cpu, address, size, _):
        nonlocal lowest_sp
        lowest_sp = min(lowest_sp, cpu.reg_read(UC_ARM_REG_SP))

    handle = cpu.hook_add(UC_HOOK_CODE, track_stack)
    try:
        assert pipe.transfer(request(0x81, 10, index=1, length=1)) == b'\0'
        assert pipe.transfer(request(0x81, 10, index=2, length=1)) == b'\0'
        assert pipe.transfer(request(0x01, 11, 0, 4)) == b''
        assert pipe.transfer(request(0x01, 11, 1, 4)) is None
        assert pipe.transfer(request(0x01, 11, 2, 2)) is None
        seed = current.start()
        current.ack(seed, 2)
        current.ack(seed, 3)
        assert pipe.transfer(request(0x01, 11, 1, 2)) == b''
        assert pipe.transfer(request(0x81, 10, index=1, length=1)) == b'\x01'
        assert pipe.transfer(request(0x81, 10, index=2, length=1)) == b'\x01'
        assert read(cpu, STATE+8, 2) == b'\x01\x01'

        def midi(byte):
            cpu.reg_write(UC_ARM_REG_R1, byte)
            # This is the native parser call site in the USB MIDI drain.
            # Feed a byte through the same linked veneer after modeling USB.
            guard = GUARD_BASE+0x10
            pipe.service(guard)

        link = current.link
        old = len(link.wire)
        current.clock()
        midi(0xfa)
        for i in range(25):
            tick = 20 + round(i * 250 / 3)
            cpu.mem_write(0x20004364, pack('<I', tick))
            midi(0xf8)
            pipe.service(entries['duplex_service'] & ~1)
        sent = bytes(link.wire[old:])
        assert b'\xb6\x12\x2e\x32\x70' in sent
        assert b'\xb6\x78\x51' in sent and b'\xb6\x78\0' in sent
        assert read(cpu, STATE+9, 1) == b'\x01'

        # Inject a checked panel report at the factory event decoder,
        # downstream of the I2C exchange. Leave the cold-boot mask alone.
        def panel(keys):
            cpu.reg_write(UC_ARM_REG_R0, keys)
            cpu.reg_write(UC_ARM_REG_R1, 0)  # Low 16 keys in this panel report.
            pipe.service(0x9fc6)
            assert word(cpu, PANEL_KEYS) == keys
            assert word(cpu, STARTUP_KEYS) == 0

        def panel_time(tick):
            current.clock(tick - current.ticks)

        panel_time(3000)
        panel(0x100)
        panel_time(3004)
        stock_display = word(cpu, DISPLAY)
        panel_time(7003)
        assert word(cpu, DISPLAY) == stock_display
        panel_time(7004)
        assert read(cpu, word(cpu, DISPLAY), 4) == bytes.fromhex('00 4c 06 5e')
        cpu.mem_write(GAIN+2, pack('<hh', 8192, 4096))
        dry_a, dry_b = 0x11110000, 0x0e000000
        data = 0x123040, -0x43310
        wire_mask = 0xfffffc00
        cpu.mem_write(RATE_REQUEST - 1, b'\x01')  # Modeled 48 kHz board clock.
        assert read(cpu, 0x20002ad3, 1) == b'\x00'  # Native Standalone has not armed the Controller path.
        expected = bytearray()
        received = bytearray()

        def tick_audio(pcm):
            waiting = word(cpu, CAPTURE_WAIT)
            cpu.mem_write(INPUT, pcm)
            pipe.service(LOCAL_GUARD)
            expected.extend(bytes(24) if waiting else stereo(pcm))
            packet = read_dma_packet(pipe)
            if packet is not None:
                assert len(packet) == 48*6
                received.extend(packet)

        for _ in range(2):
            playback_packet(pipe, data * 48)
            tick_audio(pack('<16I', *((dry_a, dry_a, dry_b, dry_b) * 4)))
        result = unpack('<16I', read(cpu, OUTPUT, 64))
        assert result[0] & wire_mask == data[0] << 8
        assert result[1] & wire_mask == ((data[1] << 8) & wire_mask)
        assert result[2::4] == (dry_b//2,)*4 and result[3::4] == (dry_b//2,)*4
        assert [x >> 8 & 3 for x in result[0::4]] == [0,1,2,3]
        assert [x >> 8 & 3 for x in result[1::4]] == [3,2,1,0]
        # Standalone never needs Controller readiness for either direction.
        assert read(cpu, 0x20002ad3, 1) == bytes(1)

        # Model the DSP's stereo return as independent from the USB OUT
        # samples. Both directions run while the stock encoder assembles IN.
        for tick in range(60):
            if tick % 12 == 10:
                playback_packet(pipe, data * 48)
            master_return = pack('<16I', *((0x08140100 + tick*256, 0x077a0200 - tick*256,
                                           dry_b, dry_b) * 4))
            tick_audio(master_return)
            if tick >= 2:
                assert word(cpu, OUTPUT) & wire_mask == data[0] << 8
        assert len(received) >= 4*48*6
        assert received == expected[:len(received)]
        assert pipe.transfer(request(0x01, 11, 0, 2)) == b''
        assert pipe.transfer(request(0x81, 10, index=2, length=1)) == b'\0'
        assert pipe.transfer(request(0x81, 10, index=1, length=1)) == b'\x01'
        cpu.mem_write(INPUT, pack('<16I', *((dry_a, dry_a, dry_b, dry_b) * 4)))
        pipe.service(LOCAL_GUARD)
        assert word(cpu, OUTPUT) & wire_mask == 0

        panel_time(8000)
        assert read(cpu, word(cpu, DISPLAY), 4) == bytes.fromhex('00 4c 06 5e')
        panel(0)
        panel_time(8004)
        panel_time(9804)
        assert word(cpu, DISPLAY) == stock_display
        panel(0x100)
        panel_time(9810)
        panel_time(13810)
        assert read(cpu, word(cpu, DISPLAY), 4) == bytes.fromhex('00 6f 39 48')
        panel(0)
        assert current.clock(4) == b''
        current.stream(False)
        assert current.clock(64) == command(seed, 8192, 126) + POLL
        current.ack(seed, 10)
        for _ in range(4):
            pipe.service(LOCAL_GUARD)
        assert current.clock(64) == command(seed, 8192, 127) + POLL
        current.ack(seed, 26)
        current.ack(seed, 32)
        assert current.clock(64) == b''
        assert word(cpu, CONTEXT) == 0
        current.level(6001)
        assert current.start() != seed
    finally:
        cpu.hook_del(handle)
    assert lowest_sp >= STACK_FLOOR, hex(lowest_sp)

    controller = StartupPipe(vsb[256:], boot=ipl)
    start_usb(controller, controller=True, expected=True, setup_peripherals=lambda c:
              stage_peripherals(c, ipl, target, [], usb_startup=True))
    controller.interrupt(bus_status=USB_RESET)
    length = unpack_from_config(stock)
    assert controller.transfer(request(0x80, 6, 0x0200, length=len(length))) == length
    assert word(controller.cpu, 0x20004a40) == 0
    original, updated = (prepare_capture(stock, app, controller=True, boot=ipl) for app in (stock, vsb[256:]))
    assert controller_packets(original) == controller_packets(updated)
    power_only(stock, ipl, vsb[256:], target, payload, stage_base=SUPERVISED_BASE)
    previous = STOCK.parents[1] / '固件交付/KDP8-R10.1'
    previous_spi = (previous / 'KDP8_R10.1_DSP.bin').read_bytes()
    previous_app = (previous / 'KaossDJ_1.06_KDP8_R10.1_USB_Duplex.vsb').read_bytes()[256:]
    previous_stage = previous_spi[STAGE_SECTOR:STAGE_SECTOR+3440]
    old = Session(stock, previous_app, ipl, previous_stage, delay=AUTO_DELAY, external_image=previous_spi,
                  configuration=profile)
    old.pipe.transfer(request(1, 11, 1, 2))
    assert read(old.cpu, 0x20002ad3, 1) == b'\0'
    playback_packet(old.pipe, (0x123456, -0x43800)*48, published=False)
    print('The previous release scheduled OUT DMA but dropped its completion in the same modeled state.')
    print('Native MCU: USB duplex packets, analog B gain, MIDI tempo/phase and Controller regression passed.')
    print(f'Lowest observed stack in these USB/audio paths: {lowest_sp:#x}.')


def unpack_from_config(stock):
    offset = 0xf6b0-0x5000
    size = int.from_bytes(stock[offset+2:offset+4], 'little')
    return stock[offset:offset+size]


if __name__ == '__main__':
    parser = ArgumentParser()
    parser.add_argument('--assembler', required=True)
    parser.add_argument('--objcopy', required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as directory:
        folder = Path(directory)
        vsb, bin_image, stage, boot, _, entries = build(
            lambda code: assemble(code, args.assembler, args.objcopy, folder), folder)
        from check_duplex_capture_irq import compare
        compare(vsb, bin_image, stage, boot, playback_packet)
        test(vsb, bin_image, stage, boot, entries)
