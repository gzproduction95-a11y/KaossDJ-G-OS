"""Replay the stuck R10.2 capture queue using real SOF and channel-28 interrupts."""
from struct import pack, unpack
from check_master_resident_startup import AUTO_DELAY, STOCK, CONTEXT
from check_master_usb_session import Session
from check_recording import GAIN, RATE_REQUEST, STATE, read, stereo, PACKET_READ_INDEX, PACKET_WRITE_INDEX, packet_index
from check_dma_capture import ISR, DMA_BANKS, ssi_words
from check_ep0 import request
from check_integrated import DMA_CHANNEL_ENABLE, EP3_CSR, USB_SOF, USB_TX_DMA, USB_TX_FIFO
from check_return_mode_matrix import word
from capture_profile import duplex_configuration
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0

CAPTURE_WAIT = CONTEXT + 48
DMA_STATUS = 0x400ff504


def run(app, spi, stage, boot, playback_packet, *, duplex, playback_first=False, stalled=False,
        half_rate=False, digital=False):
    stock = STOCK.read_bytes()[256:]
    session = Session(stock, app[256:], boot, stage, delay=AUTO_DELAY,
                      external_image=spi, configuration=duplex_configuration(stock))
    pipe, cpu = session.pipe, session.cpu
    if playback_first:
        assert pipe.transfer(request(1,11,1,2)) == b''
    seed = session.start()
    if duplex and not playback_first:
        assert pipe.transfer(request(1,11,1,2)) == b''
    cpu.mem_write(RATE_REQUEST-1, b'\x01')
    cpu.mem_write(GAIN+2, pack('<hh',8192,8192))
    if digital:
        # Feed the same long press as the panel regression through the stock decoder.
        from unicorn.arm_const import UC_ARM_REG_R1
        cpu.reg_write(UC_ARM_REG_R0, 0x100)
        cpu.reg_write(UC_ARM_REG_R1, 0)
        pipe.service(0x9fc6)
        session.clock(4)
        session.clock(4000)
        assert read(cpu, word(cpu, 0x20002a00), 4) == bytes.fromhex('00 4c 06 5e')
    # Simulate a real DSP that responds only after several silent packets.
    api, getter = 0x01000600, 0x01000700
    cpu.mem_write(0x01000054,pack('<I',api))
    cpu.mem_write(api+0x40,pack('<I',getter|1))
    cpu.mem_write(getter,bytes.fromhex('7047'))

    def mode(machine, _address, _size, _data):
        machine.reg_write(UC_ARM_REG_R0, 0 if machine.reg_read(UC_ARM_REG_R0) == channel else 3)

    cpu.hook_add(UC_HOOK_CODE,mode,begin=getter,end=getter)
    packets, expected = [], bytearray()
    for ms in range(48):
        if ms == 5:
            session.ack(seed,2)
            session.ack(seed,3)
        if duplex:
            frames = (47, 48, 49)[ms % 3] if digital else 48
            playback_packet(pipe, (0x432100, -0x234500) * frames)
        for block in range(12):
            n = ms*12+block
            samples = pack('<16i', *((0x1210000+n*256,-0x2340000-n*256,0x3210000,-0x1200000)*4))
            waiting = ms < 5 or word(cpu, CAPTURE_WAIT)
            channel, rx2, rx0, _, _ = DMA_BANKS[n%2]
            frame = unpack('<16i',samples)
            for base, idx in ((rx2,0),(rx0,2)):
                cpu.mem_write(STATE+base,ssi_words(frame[i+j]>>8 for i in range(0,16,4) for j in (idx,idx+1)))
            pipe.service(ISR)
            expected.extend(bytes(24) if waiting else stereo(samples))
        pipe.registers[EP3_CSR] &= ~1
        cpu.mem_write(DMA_CHANNEL_ENABLE,bytes(4))
        pipe.interrupt(bus_status=USB_SOF)
        tx = 1 << 28
        assert word(cpu, DMA_CHANNEL_ENABLE) & tx
        end, dest, ctrl = unpack('<III', read(cpu,USB_TX_DMA,12))
        size = ((ctrl >> 4) & 1023)+1
        if half_rate and size == 144:
            print(f'Capture guard alone still produces 144-byte packets at {ms=} with stereo OUT.')
            return
        assert dest == USB_TX_FIFO and size == 288, (ms,dest,size)
        packets.append(read(cpu,end+1-size,size))
        before = packet_index(cpu,PACKET_READ_INDEX)
        cpu.mem_write(DMA_CHANNEL_ENABLE,bytes(4))
        cpu.mem_write(DMA_STATUS,pack('<I',tx))
        pipe.service(0xdd58)
        cpu.mem_write(DMA_STATUS,bytes(4))
        assert pipe.registers[EP3_CSR] & 1
        assert read(cpu,0x20002ad3,1) == bytes(1)
        assert packet_index(cpu,PACKET_READ_INDEX) == (before+int(not stalled))%3
    assert not half_rate, 'Counterexample no longer reproduces'
    queue = (packet_index(cpu,PACKET_READ_INDEX),packet_index(cpu,PACKET_WRITE_INDEX),
             read(cpu,STATE+0x32,1)[0])
    if digital:
        def page(index, size=32):
            return pipe.transfer(request(0xc0, 0xe7, index, 0x3300, size))

        assert page(0, 4) == b'KDR9'
        for index, address in enumerate((0x20002b4c, 0x2000078c, 0x200009d8, 0x20000c24), 23):
            assert page(index) == read(cpu, address, 32)
        magic, received, consumed, active = unpack('<4I', page(23)[:16])
        assert magic == 0x44555032 and received == 48*48 and 0 < received-consumed < 128 and active & 1
        assert all(page(i)[:6] == bytes.fromhex('00214300bbdc') for i in (24,25,26))
        assert page(27) is None and page(23,33) is None
    if stalled:
        assert queue == (0,1,127) and not any(b''.join(packets)), queue
    else:
        assert queue[2] < 48 and any(packets[-1])
        assert b''.join(packets) == expected[:len(packets)*288]
    print(f'48 USB IN slots, {digital=}, {duplex=}, {playback_first=}, {stalled=}, final read/write/fill={queue}')

def compare(vsb,spi,stage,boot,playback_packet):
    previous = STOCK.parents[1] / '固件交付/KDP8-R10.2'
    old = (previous/'KaossDJ_1.06_KDP8_R10.2_USB_Duplex.vsb').read_bytes()
    assert spi == (previous/'KDP8_R10.2_DSP.bin').read_bytes()
    run(old,spi,stage,boot,playback_packet,duplex=True,stalled=True)
    # In-memory counterexample only. Restore the old BL to the 4-channel counter.
    pos = 256 + 0x8ab6 - 0x5000
    partial = vsb[:pos] + old[pos:pos+4] + vsb[pos+4:]
    run(partial, spi, stage, boot, playback_packet, duplex=True, half_rate=True)
    run(vsb, spi, stage, boot, playback_packet, duplex=True)
    run(vsb, spi, stage, boot, playback_packet, duplex=True, digital=True)
    run(vsb,spi,stage,boot,playback_packet,duplex=True,playback_first=True)
    run(vsb,spi,stage,boot,playback_packet,duplex=False)
