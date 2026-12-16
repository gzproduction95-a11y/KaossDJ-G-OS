"""Exercise only the D6 read-only requests in the linked maintenance profile with a simulated NOR."""
from struct import pack

from build_spi_diagnostic import USB_CONFIG, diagnostic_layout, standalone_chord
from check_dsp_mix import DUMP
from check_early_spi_boot import SERVICE_FLAG, trace_start
from check_ep0 import CONFIGURED, enumerate_device, request
from check_integrated import BOOT_PINS, USB_RESET
from check_recording import HERE, MODE, read
from check_recovery_control_ep0 import PROBE
from check_recovery_profile import SCRATCH, STATE, build_profile
from check_stock_sector_restore import compile_worker
from offline_spi_nor import BP, WEL, OfflineSectorNOR, MX25L1606E_12G_SFDP


def check():
    stock = (HERE.parent / "official" / "KaossDJ_v0106.vsb").read_bytes()[256:]
    image = build_profile(compile_worker())
    saved = DUMP.read_bytes()
    part = OfflineSectorNOR(saved, protected=True, stuck_busy=True)
    _, (boot, blob), *_ = diagnostic_layout(stock, standalone=True, registers=True, early_keys=True)
    assert blob.count(b"\x30\xbf") == 1
    pipe, _, _, _, bus = trace_start(image, standalone_chord(stock), False, boot + blob.index(b"\x30\xbf"),
                                     backend=part)
    cpu = pipe.cpu
    pipe.interrupt(bus_status=USB_RESET)
    assert all(pipe.transfer(setup) is None for setup in PROBE) and not bus
    enumerate_device(pipe, USB_CONFIG)
    for p, value in ((SERVICE_FLAG, 0), (SERVICE_FLAG, 0x7f), (BOOT_PINS, 8), (MODE, 1),
                     (CONFIGURED, 0), (CONFIGURED, 2)):
        old = read(cpu, p, 1)
        cpu.mem_write(p, bytes([value]))
        assert all(pipe.transfer(setup) is None for setup in PROBE)
        cpu.mem_write(p, old)
    for setup in (request(0x40, 0xd6, length=56), request(0xc1, 0xd6, length=56),
                  request(0xc0, 0xd6, index=1, length=56), request(0xc0, 0xd6, value=2, length=44),
                  request(0xc0, 0xd6, value=0xffff, length=44), request(0xc0, 0xd6, length=44),
                  request(0xc0, 0xd6, value=1, length=56), request(0xc0, 0xd6, length=0)):
        assert pipe.transfer(setup) is None
    for pending, phase in [(1, 0), (1, 10), (0, 11), (0, 0xffffffff), *((0, n) for n in range(1, 10))]:
        state = pack("<4I", pending, phase, 3, 0)
        cpu.mem_write(STATE, state)
        assert all(pipe.transfer(setup) is None for setup in PROBE) and read(cpu, STATE, 16) == state
    assert not bus

    cpu.mem_write(SCRATCH - 4, b"LEFT")
    cpu.mem_write(SCRATCH + 56, b"RGHT")
    # Set the fixture's pre-existing latch directly. D6 must preserve even this unusual combination.
    part.wel = True
    header = b"KDP1" + part.identity + bytes([BP | WEL])
    for phase in (0, 10):
        state = pack("<4I", 0, phase, 0, 0)
        cpu.mem_write(STATE, state)
        chunks = []
        for n, (start, size) in enumerate(((0, 48), (48, 36))):
            before = len(bus)
            reply = pipe.transfer(PROBE[n])
            assert reply == header + MX25L1606E_12G_SFDP[start:start + size]
            assert pipe.packets == [reply] and bus[before:] == [
                b"\x05\0", b"\x9f\0\0\0", b"\x5a" + start.to_bytes(3, "big") + bytes(1 + size)]
            chunks.append(reply[8:])
        assert b"".join(chunks) == MX25L1606E_12G_SFDP[:84] and read(cpu, STATE, 16) == state

    # Unknown data must pass through unchanged. The worker has a separate geometry gate.
    part.sfdp = bytes((7 + i * 89) & 255 for i in range(84))
    part.identity = bytes.fromhex("a2 b3 c4")
    part.protected = False
    for n, (offset, size) in enumerate(((0, 48), (48, 36))):
        assert pipe.transfer(PROBE[n]) == b"KDP1" + part.identity + bytes([WEL]) + part.sfdp[offset:offset + size]
    part.pending = (0x70000, bytes(4))
    for setup in PROBE:
        before = len(bus)
        assert pipe.transfer(setup) is None and bus[before:] == [b"\x05\0"]
    assert read(cpu, SCRATCH - 4, 4) == b"LEFT" and read(cpu, SCRATCH + 56, 4) == b"RGHT"
    assert {p[0] for p in bus} == {0x05, 0x9f, 0x5a}
    assert part.wel and not part.events and part.data == saved
    print("D6 in linked profile returned all 84 published SFDP bytes, raw JEDEC/status and an unknown table verbatim.")
    print("Idle/done, busy-only RDSR, malformed requests, every recovery lock and six mode/config gates passed.")
    print("Wire opcodes limited to 05, 9F, 5A. Contents and latch preserved. No physical board accessed.")


if __name__ == "__main__":
    check()
