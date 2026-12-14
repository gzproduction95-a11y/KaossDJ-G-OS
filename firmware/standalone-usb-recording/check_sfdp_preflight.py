"""Run the read-only KDJ4 alternative to KDJ3 in native EP0/SSI3 code against a simulated NOR."""

from hashlib import sha256
from struct import iter_unpack, pack

from build_spi_diagnostic import USB_CONFIG, diagnostic_layout, standalone_chord
from check_dsp_mix import DUMP, DUMP_SHA
from check_early_spi_boot import SERVICE_FLAG, test_key_precedence, trace_start
from check_ep0 import CONFIGURED, enumerate_device, request
from check_integrated import BOOT_PINS, USB_RESET, test_control_table
from check_recording import HERE, assemble, read
from check_spi_diagnostic import test_controller_support, test_factory_fallback
from firmware_layout import APP_ADDRESS
from offline_spi_nor import BP, WEL, OfflineSectorNOR, MX25L1606E_12G_SFDP
from sfdp_preflight import matches_documented_geometry, read_parameters

KDJ3 = "f602fc6b9d301bf9b44d3a3a814944eb3bd49e90a441c8e396b3b7aec2c368bd"
HANDLER = 0xE9DC
SCRATCH = 0x20002420


class ReadOnlyNOR(OfflineSectorNOR):
    def exchange(self, packet):
        if packet[0] not in (0x05, 0x9f, 0x03, 0x5a):
            raise AssertionError(f"unexpected serial opcode {packet[0]:02x}")
        return super().exchange(packet)


def preflight_application(stock, kdj3):
    """Return only an in-memory application body; never emits a device update file."""
    if sha256(kdj3).hexdigest() != KDJ3:
        raise ValueError("baseline does not match hardware-tested early KDJ3")
    (addr, old), (bootaddr, boot), *_ = diagnostic_layout(stock, standalone=True, registers=True, early_keys=True)
    handler = assemble("sfdp_preflight_ep0.S", (f"HANDLER_ADDRESS={addr:#x}",))
    start = addr - APP_ADDRESS
    body = bytearray(kdj3[256:])
    assert (addr, len(old), bootaddr) == (HANDLER, 256, HANDLER+256)
    assert bytes(body[start:start+256]) == old and len(handler) == 256
    body[start:start+256] = handler
    body[14:16] = bytes(2)
    body[14:16] = pack("<H", -sum(x for (x,) in iter_unpack("<H", body)) & 0xffff)
    assert body[:14] == kdj3[256:270] and body[16:start] == kdj3[272:256+start]
    assert body[start+256:] == kdj3[512+start:]
    assert sum(x for (x,) in iter_unpack("<H", body)) & 65535 == 0
    return bytes(body), bootaddr, boot


def check():
    stock = (HERE.parent / "official" / "KaossDJ_v0106.vsb").read_bytes()[256:]
    kdj3 = (HERE / "KaossDJ_1.06_Standalone_SPI_Early_Registers_OFFLINE.vsb").read_bytes()
    image, boot, code = preflight_application(stock, kdj3)
    saved = DUMP.read_bytes()
    assert sha256(saved).hexdigest() == DUMP_SHA
    keys = standalone_chord(stock)
    test_key_precedence(stock, image, boot)
    test_factory_fallback(image)
    test_control_table(stock, image)
    test_controller_support(stock, image, keys)
    for ctrl, chord in ((False, 0), (True, 0), (True, keys)):
        _, levels, _, _, bus = trace_start(image, chord, ctrl, 0xca04)
        assert levels == [0, 8] and not bus
    assert code.count(b"\x30\xbf") == 1
    part = ReadOnlyNOR(saved, protected=True, stuck_busy=True)
    pipe, levels, _, _, bus = trace_start(image, keys, False, boot+code.index(b"\x30\xbf"), backend=part)
    c = pipe.cpu
    assert levels == [0] and not bus
    pipe.interrupt(bus_status=USB_RESET)
    setup = (request(0xc0, 0xd6, length=56), request(0xc0, 0xd6, value=1, length=44))
    assert all(pipe.transfer(q) is None for q in setup) and not bus
    enumerate_device(pipe, USB_CONFIG)
    for p, value in ((SERVICE_FLAG, 0), (BOOT_PINS, 8), (CONFIGURED, 0), (CONFIGURED, 2)):
        old = read(c, p, 1)
        c.mem_write(p, bytes([value]))
        assert all(pipe.transfer(q) is None for q in setup)
        c.mem_write(p, old)
    for kind, code_value, value, index, length in [
        (0x40,0xa1,0,0,1), (0xc1,0xa0,0,0,8), (0xc0,0xaa,0,0,8),
        (0x40,0xd6,0,0,56), (0xc1,0xd6,0,0,56), (0xc0,0xd6,0,1,56),
        (0xc0,0xd6,2,0,44), (0xc0,0xd6,0,0,44), (0xc0,0xd6,1,0,56),
        (0xc0,0xd6,0,0,0), (0xc0,0xd6,0xffff,0xffff,0xffff),
        (0xc0,0xa0,1,0,8), (0xc0,0xa0,0,1,8), (0xc0,0xa0,0,0,40),
        (0xc0,0xa1,0,0,0), (0xc0,0xa1,0,0,61), (0xc0,0xa1,0xffff,14,2),
        (0xc0,0xa1,0xffff,0xffff,60), (0xc0,0xa1,0,15,1), (0x21,1,0,0,1),
    ]:
        assert pipe.transfer(request(kind, code_value, value, index, length)) is None
    assert not bus
    c.mem_write(SCRATCH-4, b"HEAD")
    c.mem_write(SCRATCH+60, b"TAIL")
    part.wel = True
    expected = b"KDJ4" + part.identity + bytes([BP | WEL])
    assert pipe.transfer(request(0xc0,0xa0,length=8)) == expected
    assert bus == [b"\x05\0", b"\x9f\0\0\0"]
    calls = []

    def transfer(*params):
        calls.append(params)
        return pipe.transfer(request(*params))

    before = len(bus)
    identity, status, parameters = read_parameters(transfer)
    assert (identity, status, parameters) == (part.identity, BP|WEL, MX25L1606E_12G_SFDP[:84])
    assert matches_documented_geometry(identity, parameters)
    assert not matches_documented_geometry(b"\x00"*3, parameters)
    for position in range(84):
        edited = bytearray(parameters)
        edited[position] ^= 1
        assert matches_documented_geometry(identity, edited) == (24 <= position < 48)
    assert len(calls) == 2
    assert bus[before:] == [p for off, n in ((0,48),(48,36)) for p in (
        b"\x05\0", b"\x9f\0\0\0", b"\x5a"+off.to_bytes(3,"big")+bytes(n+1))]
    for off, n in ((0,1),(0,60),(0xfffe,60),(0xf0000-60,60),(0xeffff,1)):
        assert pipe.transfer(request(0xc0,0xa1,off&65535,off>>16,n)) == saved[off:off+n]
        assert bus[-1] == b"\x03"+off.to_bytes(3,"big")+bytes(n)
    part.sfdp, part.identity = bytes((i*87+13)&255 for i in range(84)), bytes.fromhex("cafe10")
    assert read_parameters(transfer) == (part.identity, BP|WEL, part.sfdp)
    part.pending = (0x70000, bytes(4))
    for q in (*setup, request(0xc0,0xa0,length=8)):
        before = len(bus)
        assert pipe.transfer(q) is None and bus[before:] == [b"\x05\0"]
    assert read(c,SCRATCH-4,4) == b"HEAD" and read(c,SCRATCH+60,4) == b"TAIL"
    assert part.data == saved and part.wel and not part.events and not part.mutations
    assert {t[0] for t in bus} == {3,5,0x5a,0x9f}
    first = expected + parameters[:48]
    second = expected + parameters[48:]
    for broken in (None, second[:-1], b"KDJ3"+second[4:], second[:4]+b"xxx"+second[7:],
                   second[:7]+b"\0"+second[8:], second[:7]+b"\1"+second[8:]):
        records = iter((first, broken))
        try:
            read_parameters(lambda *_: next(records))
        except ValueError:
            pass
        else:
            raise AssertionError("host accepted incomplete or inconsistent preflight")
    count = sum(a!=b for a,b in zip(image,kdj3[256:]))
    print(f"KDJ4 EP0 256/256 bytes; {count} application bytes changed incl. checksum, SHA256 {sha256(image).hexdigest()}.")
    print("Two D6 transfers returned 84 SFDP bytes with matching ID/status; malformed and busy branches, A1 bounds passed.")
    print("Normal startup, IPL key precedence, Controller USB packets and 133 configuration words match.")
    print("Read-only SPI model observed exactly 03/05/5A/9F; flash, WEL and buffer guard bytes preserved.")


if __name__ == "__main__":
    check()
