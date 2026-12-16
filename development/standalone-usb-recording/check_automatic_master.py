"""Drive the native MCU callback from actual DSP acknowledgements in simulation."""
from struct import pack, pack_into, unpack, unpack_from

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

from check_dma_capture import DMA_BANKS, ISR, ssi_words
from check_integrated import (DMA_CHANNEL_ENABLE, EP3_CSR, USB_SOF, USB_TX_DMA, USB_TX_FIFO,
                              controller_packets, request)
from check_master_gain_bridge import PROFILE, decode_tx, reconstruct_tx, samples_for_block
from check_recording import GAIN, INPUT, OUTPUT, STATE, assemble, call, fixture, read
from check_return_mode_matrix import AudioLink, word
from check_trace_uart_mailbox import CODE, MAILBOX, SITE, STOCK, VENEER
from check_usb_timing import prepare_capture
from firmware_layout import (APP_ADDRESS, CAPTURE_STEREO_SETUP, DELTA, FLASH_CALLBACK, build_application,
                             table_delta, thumb_branch)

LOCAL_CODE = 0x20005680
ENQUEUE_CODE = LOCAL_CODE + 0xe0
SENDER_CODE = 0x20005900
STAGE_READY = 0x20005450
UART_DEFINES = (f"SESSION_CONTEXT={MAILBOX:#x}",)


def prototype_application(stock):
    """Bind the new paths to factory call sites. Executable helpers occupy simulation-only RAM."""
    image = bytearray(build_application(stock, **PROFILE, master_gain_bridge=True))
    gain_tail = DELTA + len(table_delta(stock, compact_xor=True)) + 14
    def write(address, code):
        offset = address - APP_ADDRESS
        image[offset:offset + len(code)] = code

    write(gain_tail, thumb_branch(gain_tail, VENEER+0x40))
    calls = [address for address in range(FLASH_CALLBACK, 0xffe2, 2)
             if image[address-APP_ADDRESS:address-APP_ADDRESS+4] == thumb_branch(address, 0x7da0, link=True)]
    assert len(calls) == 1
    write(calls[0], thumb_branch(calls[0], VENEER+0x80, link=True))
    # Both modes use the original encoder's first stereo pair. The Standalone
    # enqueue helper decides whether the pair contains silence or Master.
    start = CAPTURE_STEREO_SETUP-APP_ADDRESS
    write(CAPTURE_STEREO_SETUP, stock[start:start+6])
    assert image[SITE-APP_ADDRESS:SITE-APP_ADDRESS+4] == thumb_branch(SITE, STOCK, link=True)
    write(SITE, thumb_branch(SITE, VENEER, link=True))
    pack_into("<H", image, 0x0e, 0)
    pack_into("<H", image, 0x0e, -sum(unpack(f"<{len(image)//2}H", image)) & 0xffff)
    return bytes(image)


def map_stage_guard(cpu):
    addresses = {"MASTER_STAGE_READY": STAGE_READY, "STAGE_UART_CODE": CODE,
                 "STAGE_LOCAL_CODE": LOCAL_CODE, "STAGE_ENQUEUE_CODE": ENQUEUE_CODE}
    code = assemble("master_stage_guard.S", tuple(f"{name}={value:#x}" for name, value in addresses.items()))
    cpu.mem_map(VENEER, 0x1000)
    cpu.mem_write(VENEER, code)


def check_missing_stage(stock, app):
    pipe = prepare_capture(stock, app, capture_48khz=True)
    cpu = pipe.cpu
    map_stage_guard(cpu)
    baseline = fixture(stock, None)
    for block in range(12):
        input_pcm = pack("<16i", *((n+block+1)*0x13340 for n in range(16)))
        gains = pack("<hh", -8193 + block, 16383 - block)
        for machine in (cpu, baseline):
            machine.mem_write(INPUT, input_pcm)
            machine.mem_write(GAIN+2, gains)
        call(baseline, 0x8100)
        pipe.service(FLASH_CALLBACK)
        assert read(cpu, OUTPUT, 64) == read(baseline, OUTPUT, 64)
    assert capture_packet(pipe) == bytes(288)
    print("No verified staged code: factory local output continued and USB emitted only silence.")


def capture_packet(pipe):
    pipe.registers[EP3_CSR] &= ~1
    pipe.cpu.mem_write(DMA_CHANNEL_ENABLE, bytes(4))
    pipe.interrupt(bus_status=USB_SOF)
    assert int.from_bytes(read(pipe.cpu, DMA_CHANNEL_ENABLE, 4), "little") & (1 << 28)
    source, destination, control = unpack("<III", read(pipe.cpu, USB_TX_DMA, 12))
    length = ((control >> 4) & 0x3ff) + 1
    assert destination == USB_TX_FIFO and length == 48 * 6
    payload = read(pipe.cpu, source-length+1, length)
    pipe.service(0x8ac4)
    return payload


def serialized(samples):
    return b"".join(s.to_bytes(3, "little", signed=True) for s in samples)


def tagged_pair(gain, digit):
    check = (digit << 8) | (digit ^ 255)
    value = (digit << 16) | ((gain & 0xffff) ^ check)
    return gain, value - (1 << 24) if value >= (1 << 23) else value


def expected_tag(gain, token):
    return tuple(sample for digit in token.to_bytes(4, "big") for sample in tagged_pair(gain, digit))


def verify(stock, seed, gain, delay, replies, master, rollback_replies, stop_gain, loaded):
    app = prototype_application(stock)
    check_missing_stage(stock, app)
    pipe = prepare_capture(stock, app, capture_48khz=True, initialize=True)
    cpu = pipe.cpu
    cpu.mem_map(0x40008000, 0x1000)
    link = AudioLink(app, pipe=pipe)
    map_stage_guard(cpu)
    assert SENDER_CODE < CODE+len(loaded) <= 0x20005c00
    cpu.mem_write(CODE, loaded)
    cpu.mem_write(STAGE_READY, pack("<I", 1))
    cpu.mem_write(MAILBOX, bytes(60))
    cpu.mem_write(GAIN+2, pack("<h", gain))

    def foreground(token, level, action, allowed):
        before = len(link.wire)
        for reg, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2), (token, level, action)):
            cpu.reg_write(reg, value & 0xffffffff)
        pipe.service(SENDER_CODE)
        assert cpu.reg_read(UC_ARM_REG_R0) == allowed, (action, allowed)
        wire = bytes(link.wire[before:])
        if allowed:
            assert len(wire) == 33 and wire[-6:-3] == bytes((0xb6, 0x73, action))
        else:
            assert not wire

    foreground(seed, gain, delay, 1)
    assert read(cpu, STATE+0x24, 4) == pack("<I", FLASH_CALLBACK | 1)

    api = word(cpu, 0x01000054)
    mode_query = 0x01000700
    cpu.mem_write(api+0x40, pack("<I", mode_query | 1))
    cpu.mem_write(mode_query, b"\x70\x47")
    done = set()

    def dma_mode(machine, *_args):
        machine.reg_write(UC_ARM_REG_R0, 0 if machine.reg_read(UC_ARM_REG_R0) in done else 3)

    cpu.hook_add(UC_HOOK_CODE, dma_mode, begin=mode_query, end=mode_query)
    acknowledgements = {12: (2, replies[0]), 29: (3, replies[1]), 50: (7, replies[2]),
                        92: (10, rollback_replies[0]), 98: (26, rollback_replies[1]),
                        105: (32, rollback_replies[2])}
    phase, token = 0, seed+1
    capture_block = 29+2       # Discard the two DMA banks potentially filled before the acknowledgement.
    expected_usb = bytearray()
    captured = bytearray()
    previous_a, previous_b = None, None
    for block in range(112):
        if block in acknowledgements:
            phase, reply = acknowledgements[block]
            link.feed(reply[:7], 2)
            assert word(cpu, MAILBOX+4) < phase
            link.feed(reply[7:], 2)
            assert word(cpu, MAILBOX+4) == phase
        if block == 72:
            assert pipe.transfer(request(1, 11, 0, 1)) == b""
        if block == 76:
            link.feed(replies[0], 2)
            assert word(cpu, MAILBOX+4) == 7
            assert pipe.transfer(request(1, 11, 1, 1)) == b""
        if block == 88:
            cpu.mem_write(GAIN+2, pack("<h", stop_gain))
            foreground(seed+1, stop_gain, 126, 0)
            foreground(seed, stop_gain, 126, 1)
            foreground(seed, stop_gain, 127, 0)
        if block == 94:
            foreground(seed, stop_gain, 127, 0)
        if block == 96:
            foreground(seed, stop_gain+1, 127, 0)
            foreground(seed, stop_gain, 127, 1)
        if block == 106:
            link.feed(rollback_replies[0], 2)
            assert word(cpu, MAILBOX+4) == 32
        channel, rx_a, rx_b, tx_a, tx_b = DMA_BANKS[block % 2]
        dry, other, _ = samples_for_block(block)
        wet = master[block % len(master)]
        play_a = wet if capture_block <= block < 94 else dry
        live_gain = (-1, 16383, 8191, -8193)[block % 4]
        b_gain = (14000, 8192, 0, -2000)[block % 4]
        cpu.mem_write(GAIN+2, pack("<hh", live_gain, b_gain))
        cpu.mem_write(STATE+rx_a, ssi_words(play_a))
        cpu.mem_write(STATE+rx_b, ssi_words(other))
        done.clear()
        done.add(channel)
        pipe.service(ISR)
        assert read(cpu, GAIN+2, 4) == pack("<hh", live_gain, b_gain)
        if previous_a is not None:
            assert tuple(v >> 4 for v in decode_tx(read(cpu, STATE+tx_a, 32))) == previous_a, (block, "A")
            assert tuple(v >> 4 for v in decode_tx(read(cpu, STATE+tx_b, 32))) == previous_b, (block, "B")
        if 88 <= block < 94:
            previous_a = expected_tag(stop_gain, seed)
        elif 94 <= block < 105:
            previous_a = tuple(reconstruct_tx(v, stop_gain) >> 4 for v in dry)
        elif block >= 105:
            previous_a = tuple(reconstruct_tx(v, live_gain) >> 4 for v in dry)
        elif phase == 0:
            previous_a = tuple(reconstruct_tx(v, gain) >> 4 for v in play_a)
        elif phase == 2:
            previous_a = expected_tag(gain, seed)
        else:
            previous_a = expected_tag(live_gain, token)
            token += 1
        previous_b = tuple(reconstruct_tx(v, b_gain) >> 4 for v in other)
        if block < 72:
            expected_usb.extend(serialized(wet if block >= capture_block else (0,)*8))
            if (block+1) % 12 == 0:
                captured.extend(capture_packet(pipe))
        if block >= 76:
            expected_usb.extend(serialized(wet if block < 88 else (0,)*8))
            if (block-76+1) % 12 == 0:
                captured.extend(capture_packet(pipe))
    assert captured == expected_usb

    # Controller follows the stock branch and its original PCM slot ordering.
    factory = prepare_capture(stock, stock, controller=True)
    controller = prepare_capture(stock, app, controller=True)
    assert controller_packets(controller) == controller_packets(factory)
    print("MCU chose gain hold, tagged return and recording from the real UART replies.")
    print("Nine 288-byte USB packets: initial silence, exact DSP Master, pause/reopen, and silence during rollback.")
    print("On rollback, A restored native dry and live gain only after the DSP acknowledgement; B and Controller matched.")
