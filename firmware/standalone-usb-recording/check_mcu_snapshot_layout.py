"""Fit native snapshot collection in the 48 kHz MCU application; bytes stay in memory."""
from hashlib import sha256
from struct import iter_unpack, pack

from check_ep0 import request
from check_master_gain_bridge import BASELINE_SHA
from check_recording import HERE, assemble, read
from firmware_layout import APP_ADDRESS, USB_CODE, thumb_branch
from mcu_snapshot import CONTEXT, SnapshotReader, compiled_snapshot

CALLS = (0x7808, 0x7872, 0x7978)
SOURCES = (0xEDDB, 0xEB58, 0xF05E)
SOURCE_BASE = 0xE450
START, END = min(SOURCES), max(SOURCES) + 643
SETUP_HOOK = 0x8E36
UART_CALL = 0xb988
TRACE_BOX, TRACE_REPLY = 0x20002f20,0x20002fa0


def encode_map(source):
    assert len(source) == 643
    length = len(source)
    costs = [0] * (length+1)
    encoding = [b""] * length
    advances = [0] * length
    for i in range(length-1,-1,-1):
        literal = source[i:i+1]
        if literal[0] >= 128:
            literal = b"\xff" + literal
        chosen, advance = literal, 1
        cost = len(literal) + costs[i+1]
        for distance in range(1,i+1):
            offset = distance-1
            limit = min(18, length-i)
            for width in range(1,limit+1):
                if source[i+width-1] != source[i+width-1-distance]:
                    break
                if width < 3:
                    continue
                if distance <= 16 and width <= 6:
                    token = bytes((0x80 | ((width-3)<<4) | offset,))
                else:
                    token = bytes((0xc0 | ((width-3)<<2) | (offset>>8), offset&255))
                candidate = len(token) + costs[i+width]
                if candidate < cost:
                    chosen, advance, cost = token, width, candidate
        # Some maps repeat consecutive MIDI controls in otherwise identical
        # rows. An escaped low byte describes 1–32 rows of 3–6 bytes.
        for stride in range(3, min(i,6)+1):
            for width in range(1,min(length-i,32*stride)+1):
                at = i+width-1
                if source[at] != ((source[at-stride]+(width%stride==1))&255):
                    break
                if width%stride==0 and costs[i+width]+2 < cost:
                    chosen = bytes((255,((stride-3)<<5)|(width//stride-1)))
                    advance, cost = width, costs[i+width]+2
        encoding[i], advances[i], costs[i] = chosen, advance, cost
    stream = bytearray()
    pos = 0
    while pos < length:
        stream.extend(encoding[pos])
        pos += advances[pos]
    assert len(stream) == costs[0]
    return bytes(stream)


def compact_maps(original, put, reserve):
    expand = reserve(assemble("restore_midi_maps.S",("MAP_DELTA",)))
    common = original[SOURCES[0]-APP_ADDRESS:SOURCES[0]-APP_ADDRESS+643]
    for call_at, source in zip(CALLS,SOURCES):
        table = original[source-APP_ADDRESS:source-APP_ADDRESS+643]
        if source != SOURCES[0]:
            table = bytes(a^b for a,b in zip(common,table))
        packed = reserve(encode_map(table))
        # Only the original r1 source load and BL change. The destination and
        # surrounding factory mode decisions stay in the original routine.
        assert original[call_at-APP_ADDRESS:call_at-APP_ADDRESS+4] == thumb_branch(call_at,0xd8a8,link=True)
        offset = packed-SOURCE_BASE
        assert 0 <= offset < 4096
        immediate = pack("<HH", 0xf205 | ((offset>>11)<<10),
                         ((offset>>8 & 7)<<12) | 0x0100 | (offset&255))
        put(call_at-8, immediate)
        put(call_at, thumb_branch(call_at,expand,link=True))


def build_snapshot_layout(baseline, *, trace_endpoint=None, deferred=False, transport=False,
                          dual_receive=False):
    assert sha256(baseline).hexdigest() == BASELINE_SHA
    original = baseline[256:]
    image = bytearray(original)
    cursor = START
    def put(address, code):
        index = address - APP_ADDRESS
        image[index:index+len(code)] = code
    def reserve(data):
        nonlocal cursor
        start = cursor
        cursor = start + len(data)
        assert cursor <= END, f"application space exceeded by {cursor-END} bytes"
        put(start, data)
        return start
    compact_maps(original,put,reserve)
    padding = (-cursor) % 4
    if padding:
        reserve(bytes(padding))
    if transport:
        assert trace_endpoint is None and deferred
        trace_defs = (f"TRACE_MAILBOX={TRACE_BOX:#x}",f"TRACE_SCRATCH={TRACE_REPLY:#x}",
                      f"TRACE_NEXT={USB_CODE|1:#x}",f"TRACE_CONTEXT={CONTEXT:#x}")
        trace_endpoint = reserve(assemble("trace_mailbox_ep0.S",trace_defs))
        uart_entry = reserve(assemble("trace_uart_resident.S",trace_defs))
        assert original[UART_CALL-APP_ADDRESS:UART_CALL-APP_ADDRESS+4] == thumb_branch(UART_CALL,0xb6b8,link=True)
        put(UART_CALL,thumb_branch(UART_CALL,uart_entry,link=True))
    handler = cursor
    next_setup = USB_CODE if trace_endpoint is None else trace_endpoint
    opts = dict(next_setup=next_setup,deferred=deferred,trace_mailbox=TRACE_BOX if transport else None,
                dual_receive=dual_receive)
    provisional, _ = compiled_snapshot(observer=handler,**opts)
    observer = (handler+len(provisional)+3)&~3
    ep0,audio = compiled_snapshot(observer=observer,**opts)
    assert reserve(ep0) == handler
    reserve(bytes(observer-cursor))
    assert reserve(audio) == observer
    if deferred:
        assert cursor % 4 == 0
        poll_defs = (f"SNAPSHOT_CONTEXT={CONTEXT:#x}", f"SNAPSHOT_ENTRY={observer:#x}")
        if transport:
            poll_defs += (f"TRACE_MAILBOX={TRACE_BOX:#x}",)
        poll = reserve(assemble("mcu_snapshot_poll.S",poll_defs))
        assert original[0xb998-APP_ADDRESS:0xb99c-APP_ADDRESS] == thumb_branch(0xb998,0xb97e,link=True)
        put(0xb998,thumb_branch(0xb998,poll,link=True))
    assert original[SETUP_HOOK-APP_ADDRESS:SETUP_HOOK-APP_ADDRESS+4] == thumb_branch(SETUP_HOOK,USB_CODE)
    put(SETUP_HOOK,thumb_branch(SETUP_HOOK,handler))
    put(0x500e,bytes(2))
    put(0x500e,pack("<H",-sum(x for x, in iter_unpack("<H", image))&65535))
    assert sum(x for x, in iter_unpack("<H",image))&65535 == 0
    return bytes(image), (handler,observer,END-cursor)


def check_maps(original, candidate):
    from audio_probe import machine
    from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R5, UC_ARM_REG_SP
    destination = 0x20003d72
    for rom in (original,candidate):
        cpu = machine(rom)
        for call_at, source in zip(CALLS, SOURCES):
            # Run the original destination-adjacent source setup, then the actual BL.
            # Give the same destination as memcpy with two untouched sentinels.
            cpu.reg_write(UC_ARM_REG_R0,destination)
            cpu.reg_write(UC_ARM_REG_R5,SOURCE_BASE)
            cpu.mem_write(destination-4,b"LEFT"+b"\xcd"*643+b"RGHT")
            cpu.reg_write(UC_ARM_REG_SP,0x20007ff8)
            cpu.emu_start((call_at-8)|1,call_at+4,count=16000)
            assert cpu.reg_read(UC_ARM_REG_PC)==call_at+4
            assert read(cpu,destination-4,651)==b"LEFT"+original[source-APP_ADDRESS:source-APP_ADDRESS+643]+b"RGHT"
            assert cpu.reg_read(UC_ARM_REG_R0)==destination
    print("All three native map loads match the 643 original bytes and both RAM guards.")


def check_mode_initialization(original,candidate,*,boot=None):
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP
    from check_ep0 import SRAM_SIZE, ControlPipe
    from check_integrated import BOOT_PINS
    from check_recording import RAM
    lowest = RAM+SRAM_SIZE
    for pins, device_mode in ((0,0), (8,0), (0,0x7e), (8,0x7f)):
        states = []
        for application in (original,candidate):
            pipe = ControlPipe(application,boot=boot)
            pipe.cpu.mem_write(BOOT_PINS,pack("<I",pins))
            pipe.cpu.mem_write(0x20002400,bytes([device_mode]))
            def watch_stack(cpu,*_):
                nonlocal lowest
                lowest = min(lowest,cpu.reg_read(UC_ARM_REG_SP))
            pipe.cpu.hook_add(UC_HOOK_CODE,watch_stack)
            pipe.cpu.reg_write(UC_ARM_REG_SP,RAM+SRAM_SIZE-8)
            pipe.cpu.emu_start(0xcab7,0xcaba,count=50000)
            assert pipe.cpu.reg_read(UC_ARM_REG_PC) == 0xcaba
            states.append((read(pipe.cpu,0x20003b4c,0x226+643),read(pipe.cpu,0x20000e70,0x260)))
        assert states[0] == states[1], (pins,device_mode)
    assert lowest >= 0x20005700
    print(f"Full factory initialization from 0xcab6 matched in four scenarios; lowest modeled SP {lowest:#x}.")


if __name__ == "__main__":
    from check_integrated import controller_packets, test_update_entry
    from check_usb_timing import prepare_capture
    stock = (HERE.parent/"official/KaossDJ_v0106.vsb").read_bytes()[256:]
    baseline = (HERE/"KaossDJ_1.06_Standalone_SSI0_48k_DIAGNOSTIC.vsb").read_bytes()
    candidate, addresses = build_snapshot_layout(baseline,deferred=True,transport=True)
    check_maps(baseline[256:],candidate)
    check_mode_initialization(baseline[256:],candidate)
    standalone = prepare_capture(stock,candidate,capture_48khz=True)
    reader = SnapshotReader(standalone.transfer)
    assert reader.start(317).committed==0
    assert reader.close(317).committed==0
    controller = prepare_capture(stock,candidate,controller=True)
    assert controller.transfer(request(0xc0,0xdc,317,7,16)) is None
    assert controller_packets(controller)==controller_packets(prepare_capture(stock,baseline[256:],controller=True))
    test_update_entry(stock,candidate)
    print(f"Linked EP0 @ {addresses[0]:#x}, callback @ {addresses[1]:#x}, remaining {addresses[2]} bytes.")
