"""Run the fixed recovery request/status controls in the original KDJ3 USB simulation."""
from hashlib import sha256
from struct import pack

from unicorn import UC_HOOK_MEM_WRITE

from build_spi_diagnostic import SETUP_HOOK, USB_CONFIG, build_spi_image, diagnostic_layout, standalone_chord
from check_early_spi_boot import SERVICE_FLAG, trace_start
from check_ep0 import CONFIGURED, enumerate_device, request
from check_integrated import BOOT_PINS, USB_RESET
from check_recording import HERE, MODE, VSB_SHA, assemble, read
from check_spi_read import IDENTITY
from firmware_layout import APP_END, thumb_branch

HANDLER = 0x14000
STATE = 0x20005000
SCRATCH = 0x20005020
START = request(0x40, 0xd8)
STATUS = request(0xc0, 0xd9, length=16)
CAPABILITY = request(0xc0, 0xd7, length=16)
IDENTIFICATION = pack("<4sIII", b"KDR1", 1, 0x70000, 4096)
PROBE = tuple(request(0xc0, 0xd6, value=part, length=length) for part, length in enumerate((56, 44)))


def install_recovery_control(cpu, next_handler, *, state=STATE, scratch=SCRATCH, address=HANDLER):
    """Install into an already initialized Unicorn CPU, chaining to its existing KDJ3 handler."""
    assert next_handler % 2 == 0 and address % 4096 == 0 and address >= APP_END
    assert state % 4 == scratch % 4 == 0 and (state + 16 <= scratch or scratch + 56 <= state)
    assert read(cpu, SETUP_HOOK, 4) == thumb_branch(SETUP_HOOK, next_handler)
    shared = (f"RECOVERY_STATE={state:#x}", f"RECOVERY_SCRATCH={scratch:#x}")
    probe = assemble("recovery_probe_ep0.S", shared)
    code = assemble("recovery_control_ep0.S", (*shared, f"RECOVERY_NEXT={next_handler | 1:#x}",
                    f"RECOVERY_PROBE={(address + 0x200) | 1:#x}"))
    assert len(code) <= 320 and len(probe) <= 0x120
    cpu.mem_map(address, 4096)
    cpu.mem_write(address, code)
    cpu.mem_write(address + 0x200, probe)
    cpu.mem_write(SETUP_HOOK, thumb_branch(SETUP_HOOK, address))
    return code


def check():
    vsb = (HERE.parent / "official" / "KaossDJ_v0106.vsb").read_bytes()
    assert sha256(vsb).hexdigest() == VSB_SHA
    options = dict(standalone=True, registers=True, early_keys=True)
    app = build_spi_image(vsb, **options)[256:]
    previous, (boot, blob), *_ = diagnostic_layout(vsb[256:], **options)
    assert blob.count(b"\x30\xbf") == 1
    old_pipe, _, _, _, old_spi = trace_start(
        app, standalone_chord(vsb[256:]), False, boot + blob.index(b"\x30\xbf"))
    old_pipe.interrupt(bus_status=USB_RESET)
    enumerate_device(old_pipe, USB_CONFIG)
    assert all(old_pipe.transfer(x) is None for x in (CAPABILITY, *PROBE)) and not old_spi
    pipe, _, _, flash, transactions = trace_start(
        app, standalone_chord(vsb[256:]), False, boot + blob.index(b"\x30\xbf"))
    cpu = pipe.cpu
    assert read(cpu, SERVICE_FLAG, 1) == b"\x53"
    code = install_recovery_control(cpu, previous[0])
    cpu.mem_write(STATE, bytes(16))
    for p in (STATE, SCRATCH):
        cpu.mem_write(p - 4, b"left")
        cpu.mem_write(p + 16, b"rght")
    stores = []
    def watch_state(_cpu, _kind, a, size, val, _context):
        stores.append((a, size, val))
    cpu.hook_add(UC_HOOK_MEM_WRITE, watch_state, begin=STATE, end=STATE + 15)
    pipe.interrupt(bus_status=USB_RESET)
    assert all(pipe.transfer(x) is None for x in (CAPABILITY, START, STATUS))
    enumerate_device(pipe, USB_CONFIG)
    assert pipe.transfer(CAPABILITY) == IDENTIFICATION and not transactions
    assert pipe.transfer(STATUS) == bytes(16)
    factory = request(0xc0, 0xa0, length=8)
    assert pipe.transfer(factory) == b"KDJ3" + IDENTITY + b"\0"
    offset, n = 0x70014, 13
    flash_read = request(0xc0, 0xa1, offset & 0xffff, offset >> 16, n)
    assert pipe.transfer(flash_read) == flash[offset:offset+n]
    assert [op[0] for op in transactions] == [0x9f, 3]
    earlier = list(transactions)

    for setup in (request(0x40, 0xd7, length=16), request(0xc1, 0xd7, length=16),
                  request(0xc0, 0xd7, value=1, length=16), request(0xc0, 0xd7, index=1, length=16),
                  request(0xc0, 0xd7, length=0), request(0xc0, 0xd7, length=17),
                  request(0xc0, 0xd8), request(0x41, 0xd8), request(0x40, 0xd8, value=1),
                  request(0x40, 0xd8, index=1), request(0x40, 0xd8, length=1),
                  request(0x40, 0xd9, length=16), request(0xc1, 0xd9, length=16),
                  request(0xc0, 0xd9, value=1, length=16), request(0xc0, 0xd9, index=1, length=16),
                  request(0xc0, 0xd9, length=0), request(0xc0, 0xd9, length=15),
                  request(0xc0, 0xd9, length=17), request(0xc0, 0xd9, length=65535)):
        assert pipe.transfer(setup) is None, setup.hex()
    for p, replacement in ((SERVICE_FLAG, 0), (SERVICE_FLAG, 0x7f), (BOOT_PINS, 8),
                           (MODE, 1), (CONFIGURED, 0), (CONFIGURED, 2)):
        saved = read(cpu, p, 1)
        cpu.mem_write(p, bytes([replacement]))
        assert all(pipe.transfer(x) is None for x in (CAPABILITY, START, STATUS))
        cpu.mem_write(p, saved)
    assert not stores
    assert pipe.transfer(START) == b"" and pipe.transfer(START) == b""
    assert pipe.transfer(STATUS) == pack("<4I", 1, 0, 0, 0)
    assert stores == [(STATE, 4, 1)]
    # Inject poller progress as the boundary; no poller runs in this EP0 fixture.
    blocked = [(1, 0, 0, 0), (1, 10, 16, 0), (0, 11, 3, 0x12345678), (0, 0xffffffff, 3, 7)]
    blocked.extend((0, phase, phase + 1, 0) for phase in range(1, 10))
    for example in blocked:
        current = pack("<4I", *example)
        cpu.mem_write(STATE, current)
        assert pipe.transfer(factory) is None and pipe.transfer(flash_read) is None
        assert pipe.transfer(request(0xc0, 0xa0, length=40)) is None
        assert pipe.transfer(request(0x80, 8, length=1)) == b"\1"
        assert pipe.transfer(CAPABILITY) == IDENTIFICATION
        assert pipe.transfer(STATUS) == current
        assert pipe.packets == [current]
        assert pipe.transfer(START) == b"" and pipe.transfer(START) == b""
        assert pipe.transfer(STATUS) == current and read(cpu, STATE, 16) == current
    assert transactions == earlier
    done = pack("<4I", 0, 10, 16, 0)
    cpu.mem_write(STATE, done)
    assert pipe.transfer(START) == b"" and pipe.transfer(STATUS) == done
    assert pipe.transfer(factory) == b"KDJ3" + IDENTITY + b"\0"
    assert pipe.transfer(flash_read) == flash[offset:offset+n]
    assert [op[0] for op in transactions[len(earlier):]] == [0x9f, 3]
    assert stores == [(STATE, 4, 1)]
    for p in (STATE, SCRATCH):
        assert read(cpu, p - 4, 4) == b"left" and read(cpu, p + 16, 4) == b"rght"
    print(f"{len(code)} bytes of simulated Thumb code; native KDJ3 boot, descriptors, ID and fixed read passed.")
    print("Exactly one pending store; repeated start, in-progress, finished and failed states preserved.")
    print("Legacy KDJ3 rejected D7. Recovery D7 returned KDR1 / ABI 1 / sector 0x70000 / 4096 bytes.")
    print("19 malformed requests and six mode/config gates stalled. D7/D8/D9 generated zero SPI transactions.")
    print("Pending, phases 1..9, failed and unknown blocked A0/A1 without SPI activity; done unlocked original reads.")


if __name__ == "__main__":
    check()
