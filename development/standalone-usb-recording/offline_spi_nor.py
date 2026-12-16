"""In-memory NOR model for the fixed KAOSS DJ restore experiments.

No USB or hardware access. Status poll counts and injected faults are test
inputs. They do not characterize a physical Flash part or its power-loss state.
"""

from recovery_resident_data import AUTOCAL_SECTORS, DUPLEX_SECTORS, MASTER_SECTORS, RESIDENT_SECTORS, PROBE_SECTORS

SECTOR_BASE = 0x70000
MAINTENANCE_SECTORS = (SECTOR_BASE, 0x74000, 0x7f000)
SECTOR_BYTES = 4096
PAGE_BYTES = 256
WIP, WEL, BP = 0x01, 0x02, 0x1c
READ_ID, READ, RDSR, WREN, WRDI, ERASE, PROGRAM = 0x9f, 0x03, 0x05, 0x06, 0x04, 0x20, 0x02
RDSFDP = 0x5a
# Macronix PM1548 Rev. 1.9 (2017-11-13), Tables 9–11. This is the
# published MX25L1606E -12G fixture, not a read from the KAOSS DJ board.
MX25L1606E_12G_SFDP = (
    bytes.fromhex("53 46 44 50 00 01 01 ff 00 00 01 09 30 00 00 ff c2 00 01 04 60 00 00 ff")
    + b"\xff" * (0x30 - 0x18)
    + bytes.fromhex("e5 20 81 ff ff ff ff 00 00 ff 00 ff 08 3b 00 ff ee ff ff ff "
                    "ff ff 00 ff ff ff 00 ff 0c 20 10 d8 00 ff 00 ff")
    + b"\xff" * (0x60 - 0x54)
    + bytes.fromhex("00 36 00 27 f6 4f ff ff fe cf ff ff ff ff ff ff")
)


class SimulatedPowerLoss(RuntimeError):
    """The model has applied a torn mutation and discarded its volatile state."""


class OfflineSectorNOR:
    """Model SPI bytes under asserted CS with exchange(), then release CS with finish()."""

    def __init__(self, image, *, identity=bytes.fromhex("c22015"), protected=False,
                 busy_polls=2, silent_at=None, cut_at=None, stuck_busy=False, sfdp=MX25L1606E_12G_SFDP,
                 three=False, resident=False, master=False, autocal=False, probe=False, duplex=False):
        assert sum((three, resident, master, autocal, probe, duplex)) <= 1
        self.writable = DUPLEX_SECTORS if duplex else PROBE_SECTORS if probe else AUTOCAL_SECTORS if autocal else (
            MASTER_SECTORS if master else
            RESIDENT_SECTORS if resident else MAINTENANCE_SECTORS if three else (SECTOR_BASE,)
        )
        if not self.writable[-1] + SECTOR_BYTES <= len(image) <= 1 << 24 or len(identity) != 3:
            raise ValueError("expected a three-byte JEDEC identity and an image containing the recovery sector")
        if busy_polls < 0 or any(n is not None and n < 1 for n in (silent_at, cut_at)):
            raise ValueError("poll budget must be nonnegative and mutation ordinals start at one")
        if silent_at is not None and silent_at == cut_at:
            raise ValueError("use distinct ordinals for a silent failure and a power cut")
        self.data = bytearray(image)
        self.identity = bytes(identity)
        self.sfdp = bytes(sfdp)
        self.protected = protected
        self.busy_polls = busy_polls
        self.silent_at = silent_at
        self.cut_at = cut_at
        self.stuck_busy = stuck_busy
        self.events = []
        self.wel = False
        self.pending = None
        self.remaining_polls = 0
        self.mutations = 0

    @property
    def status(self):
        return (BP if self.protected else 0) | (WEL if self.wel else 0) | (WIP if self.pending else 0)

    def exchange(self, packet):
        """Return the byte clocked out while receiving the last byte of packet."""
        opcode, size = packet[0], len(packet)
        if opcode not in (READ_ID, READ, RDSR, WREN, WRDI, ERASE, PROGRAM, RDSFDP):
            raise ValueError(f"forbidden NOR opcode 0x{opcode:02x}")
        if self.pending and opcode != RDSR:
            raise ValueError(f"NOR busy during command 0x{opcode:02x}")
        if opcode == RDSFDP:
            if size <= 5:  # Opcode, three address bytes, one dummy byte.
                return 0
            offset = int.from_bytes(packet[1:4], "big") + size - 6
            return self.sfdp[offset] if offset < len(self.sfdp) else 0xff
        if opcode == READ_ID and size >= 2:
            if size > 4:
                raise ValueError("expected at most three JEDEC identity bytes")
            return self.identity[size - 2]
        if opcode == RDSR and size >= 2:
            value = self.status
            if self.pending and not self.stuck_busy:
                self.remaining_polls -= 1
                if self.remaining_polls <= 0:
                    self._complete()
            return value
        if opcode in (WREN, WRDI) and size != 1:
            raise ValueError("write latch commands take no parameters")
        if opcode in (ERASE, PROGRAM, READ) and size >= 4:
            address = int.from_bytes(packet[1:4], "big")
            if opcode == ERASE and (address not in self.writable or size != 4):
                raise ValueError("erase outside the fixed maintenance sector list")
            if opcode == PROGRAM:
                sector = address & ~(SECTOR_BYTES-1)
                end = address + size - 4
                if sector not in self.writable or end > sector + SECTOR_BYTES:
                    raise ValueError("page program outside the recovery sector")
                if size - 4 > PAGE_BYTES - address % PAGE_BYTES:
                    raise ValueError("page program would wrap at a 256-byte boundary")
            if opcode == READ:
                if address >= len(self.data) or address + size - 4 > len(self.data):
                    raise ValueError("read outside supplied image")
                if size > 4:
                    return self.data[address + size - 5]
        return 0

    def finish(self, packet):
        """Commit a well-formed transaction at CS rising. Poll RDSR to finish mutations."""
        opcode = packet[0]
        if opcode in (RDSR, READ_ID, READ, RDSFDP):
            return
        if opcode not in (WREN, WRDI, ERASE, PROGRAM):
            raise ValueError(f"forbidden NOR opcode 0x{opcode:02x}")
        if (opcode == ERASE and len(packet) != 4) or (opcode == PROGRAM and len(packet) < 5):
            raise ValueError("incomplete NOR mutation")
        self.exchange(packet)  # Recheck address and bounds before any mutation.
        self.events.append(bytes(packet))
        if opcode in (WREN, WRDI):
            self.wel = opcode == WREN
            return
        enabled = self.wel
        self.wel = False
        if not enabled or self.protected:
            return
        address = int.from_bytes(packet[1:4], "big")
        if opcode == ERASE:
            target = b"\xff" * SECTOR_BYTES
        else:
            page_start = address - address % PAGE_BYTES
            if self.data[page_start:page_start + PAGE_BYTES] != b"\xff" * PAGE_BYTES:
                raise ValueError("page program requires the entire target page to have been erased")
            target = bytes(packet[4:])
        self.mutations += 1
        self.pending = (address, target)
        self.remaining_polls = self.busy_polls
        if self.mutations == self.cut_at:
            self.power_cut()
            raise SimulatedPowerLoss(f"simulated power loss during mutation {self.mutations}")
        if self.busy_polls == 0 and not self.stuck_busy:
            self._complete()

    def _complete(self):
        address, target = self.pending
        if self.mutations != self.silent_at:
            self.data[address:address + len(target)] = target
        self.pending = None
        self.remaining_polls = 0

    def power_cut(self):
        # One deterministic torn pattern: apply alternate requested bit changes.
        # This exercises recovery from partial bytes as well as partial pages.
        if self.pending:
            address, target = self.pending
            apply_bit = True
            for offset, byte in enumerate(target, address):
                changes = self.data[offset] ^ byte
                while changes:
                    bit = changes & -changes
                    if apply_bit:
                        self.data[offset] ^= bit
                    apply_bit = not apply_bit
                    changes ^= bit
        self.pending = None
        self.remaining_polls = 0
        self.wel = False


def self_test():
    def transfer(nor, payload):
        received = bytes(nor.exchange(payload[:length]) for length in range(1, len(payload) + 1))
        nor.finish(payload)
        return received

    def rejected(nor, payload):
        try:
            transfer(nor, payload)
        except ValueError:
            return
        raise AssertionError(f"unexpectedly accepted {payload[:8].hex()}")

    def command(opcode, address, payload=b""):
        return bytes([opcode]) + address.to_bytes(3, "big") + payload

    def status(nor):
        return transfer(nor, b"\x05\0")[1]

    end = SECTOR_BASE + SECTOR_BYTES
    base = b"\x33" * (end + 64)
    nor = OfflineSectorNOR(base)
    erase = command(ERASE, SECTOR_BASE)
    page = command(PROGRAM, SECTOR_BASE, bytes(256))
    assert transfer(nor, b"\x9f\0\0\0")[1:] == nor.identity
    assert transfer(nor, command(READ, SECTOR_BASE - 1, bytes(4)))[4:] == base[SECTOR_BASE-1:SECTOR_BASE+3]
    for invalid in (b"\x01\0", b"\x60", b"\xc7", b"\xd8", command(ERASE, SECTOR_BASE+1),
                    command(ERASE, end), command(PROGRAM, end-1, b"xx"), command(PROGRAM, SECTOR_BASE+255, b"xx"),
                    command(PROGRAM, SECTOR_BASE-1, b"x"), page+b"x", command(PROGRAM, SECTOR_BASE), b"\x06\0"):
        rejected(nor, invalid)
    transfer(nor, b"\x06")
    assert status(nor) == WEL
    transfer(nor, b"\x04")
    transfer(nor, erase)
    assert status(nor) == 0 and nor.data == base
    transfer(nor, b"\x06")
    transfer(nor, erase)
    rejected(nor, b"\x06")
    assert nor.data == base and [status(nor) for _ in range(3)] == [WIP, WIP, 0]
    assert nor.data[SECTOR_BASE:end] == b"\xff" * SECTOR_BYTES
    transfer(nor, b"\x06")
    transfer(nor, page)
    while status(nor) & WIP:
        pass
    transfer(nor, b"\x06")
    rejected(nor, command(PROGRAM, SECTOR_BASE, b"\xff"))
    assert nor.data[SECTOR_BASE:SECTOR_BASE + 256] == bytes(256)
    assert nor.data[:SECTOR_BASE] == base[:SECTOR_BASE] and nor.data[end:] == base[end:]
    for kwargs in (dict(protected=True), dict(silent_at=1)):
        nor = OfflineSectorNOR(base, **kwargs)
        transfer(nor, b"\x06")
        transfer(nor, erase)
        while status(nor) & WIP:
            pass
        assert nor.data == base and nor.status == (BP if nor.protected else 0)
    for pkt in (erase, page):
        start_image = bytearray(base)
        if pkt == page:
            start_image[SECTOR_BASE:SECTOR_BASE+PAGE_BYTES] = b"\xff" * PAGE_BYTES
        nor = OfflineSectorNOR(start_image, cut_at=1)
        transfer(nor, b"\x06")
        try:
            transfer(nor, pkt)
        except SimulatedPowerLoss:
            pass
        else:
            raise AssertionError("power cut not injected")
        assert nor.status == 0 and nor.data[:SECTOR_BASE] == base[:SECTOR_BASE] and nor.data[end:] == base[end:]
        assert nor.data[SECTOR_BASE] not in (0x00, 0x33, 0xff)
    half_page = bytearray(base)
    half_page[SECTOR_BASE:SECTOR_BASE+PAGE_BYTES] = b"\xff" * PAGE_BYTES
    half_page[SECTOR_BASE+PAGE_BYTES-1] = 0xfe
    nor = OfflineSectorNOR(half_page)
    transfer(nor, b"\x06")
    rejected(nor, command(PROGRAM, SECTOR_BASE, b"\x7f"))
    assert nor.data == half_page and not nor.mutations
    nor = OfflineSectorNOR(base, stuck_busy=True)
    transfer(nor, b"\x06")
    transfer(nor, erase)
    assert all(status(nor) == WIP for _ in range(10)) and nor.data == base
    nor.power_cut()
    assert status(nor) == 0 and nor.data != base
    print("Offline NOR model: allowed commands, address/page limits, latches, polling, protection, "
          "torn erase/program, timeout and silent failure passed.")


if __name__ == "__main__":
    self_test()
