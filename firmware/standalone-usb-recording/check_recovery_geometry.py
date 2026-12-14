"""Run the native recovery worker to its SFDP gate using only simulated parts."""

from hashlib import sha256

from unicorn.arm_const import UC_ARM_REG_R0

from check_dsp_mix import DUMP, DUMP_SHA
from check_recording import HERE, VSB_SHA, call, fixture
from check_recovery_profile import build_profile
from check_spi_read import install_spi
from check_stock_sector_restore import FAILED, SCAN, compile_worker, worker_job
from offline_spi_nor import MX25L1606E_12G_SFDP, OfflineSectorNOR, RDSFDP


class TracedNOR(OfflineSectorNOR):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.traffic = []

    def finish(self, packet):
        self.traffic.append(bytes(packet))
        super().finish(packet)


def replaced(table, offset, value):
    changed = bytearray(table)
    changed[offset] = value
    return bytes(changed)


def check():
    stock = (HERE.parent / "official" / "KaossDJ_v0106.vsb").read_bytes()
    backup = DUMP.read_bytes()
    assert sha256(stock).hexdigest() == VSB_SHA and sha256(backup).hexdigest() == DUMP_SHA
    app = build_profile(compile_worker())
    table = MX25L1606E_12G_SFDP
    variants = [
        ("documented -12G table", table, True),
        ("unpublished padding differs", replaced(table, 0x18, 0), True),
        ("same JEDEC no response", b"", False),
        ("same JEDEC zero response", bytes(len(table)), False),
        ("truncated descriptors", table[:0x4e], False),
        ("unrecognized SFDP revision", replaced(table, 4, 6), False),
        ("extra sector map header", replaced(table, 6, 2), False),
        ("misplaced BFPT", replaced(table, 0x0c, 0x60), False),
        ("short BFPT", replaced(table, 0x0b, 8), False),
        ("4 KiB uniform flag absent", replaced(table, 0x30, 0xe7), False),
        ("4 KiB opcode differs", replaced(table, 0x31, 0xd8), False),
        ("4-byte addressing", replaced(table, 0x32, 0x85), False),
        ("density differs", replaced(table, 0x37, 1), False),
        ("type 1 exponent differs", replaced(table, 0x4c, 0x10), False),
        ("type 1 opcode differs", replaced(table, 0x4d, 0x21), False),
        ("20h also mapped to 64 KiB", replaced(table, 0x4f, 0x20), False),
    ]
    for label, sfdp, accepted in variants:
        chip = TracedNOR(backup, sfdp=sfdp)
        job = worker_job(app, chip)
        job.tick()
        _, phase, _, error = job.tick()
        assert (phase, error) == ((SCAN, 0) if accepted else (FAILED, 11)), label
        expected_ops = [0x05, 0x9f, RDSFDP] + ([0x03, 0x03] if accepted else [])
        assert [packet[0] for packet in chip.traffic] == expected_ops, label
        assert chip.traffic[2] == bytes([RDSFDP]) + bytes(4 + 0x54)
        assert chip.data == backup and not chip.events, label
    chip = TracedNOR(backup, identity=bytes.fromhex("c22014"))
    job = worker_job(app, chip)
    assert job.finish() == (FAILED, 5) and [p[0] for p in chip.traffic] == [0x05, 0x9f]
    cpu = fixture(stock[256:], None)
    install_spi(cpu)
    call(cpu, 0xd34c)  # Select the simulated peripheral with native code.
    cpu.reg_write(UC_ARM_REG_R0, RDSFDP)
    try:
        call(cpu, 0xd35e)
    except AssertionError as error:
        assert "read-only fixture" in str(error)
    else:
        raise AssertionError("KDJ3 default read-only fixture unexpectedly accepted 5Ah")
    print(f"{len(variants)} geometry cases, wrong JEDEC and default KDJ3 command set passed.")
    print("All accepted only reached SCAN; all geometry failures stopped before writes with error 11.")


if __name__ == "__main__":
    check()
