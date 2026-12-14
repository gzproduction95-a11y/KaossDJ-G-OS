"""Fault-inject the host recovery session with an in-memory USB transport."""
from struct import pack
from unittest import TestCase

from check_dsp_mix import DUMP
from check_spi_collector import Device
from offline_spi_nor import MX25L1606E_12G_SFDP
from recovery_session import CAPABILITY, CAPABILITY_THREE, EXPECTED_IDENTITY, SECTOR, recover_original


class HostFixture(Device):
    def __init__(self, original, *, fault=None, three=False):
        signature, chip = EXPECTED_IDENTITY
        super().__init__(bytearray(original), chip, signature)
        self.reference = original
        self.data[SECTOR+15] ^= 1
        self.injection = fault
        self.three = three
        self.pending = self.phase = self.starts = self.ticks = 0

    def control(self, kind, code, value, index, length):
        if code == 0xd7:
            return None if self.injection == "legacy" else CAPABILITY_THREE if self.three else CAPABILITY
        if code == 0xd6:
            part = MX25L1606E_12G_SFDP[:48] if value == 0 else MX25L1606E_12G_SFDP[48:84]
            if self.injection == "no geometry":
                part = bytes(len(part))
            return b"KDP1" + self.chip + bytes([28 if self.injection == "protected" else 0]) + part
        if code == 0xd9:
            raw = pack("<4I",self.pending,self.phase,0,int(self.phase == 11))
            return raw+pack("<I",2 if self.phase==10 else 0) if self.three else raw
        if code == (0xde if self.three else 0xd8):
            assert self.phase == 0 and self.pending == 0
            assert (kind, value, index, length) == (0x40, 0, 0, 0)
            self.starts += 1
            if self.injection != "start lost":
                self.pending = 1
            if self.injection in ("ack lost", "start lost"):
                raise OSError("emulated lost transfer")
            return b""
        return super().read(kind, code, value, index, length)

    def wait(self):
        assert self.phase < 10
        self.ticks += 1
        self.pending = 0
        if self.injection == "reset":
            self.phase = 0
        elif self.injection == "timeout" or self.ticks == 1:
            self.phase = 6
        else:
            self.phase = 10
            self.data[:] = self.reference
            if self.injection == "postcheck":
                self.data[1] ^= 1

    def recover(self):
        return recover_original(self.control, self.reference, wait=self.wait, progress=lambda *_: None,
                                clock=lambda: self.ticks, timeout=4, three=self.three)


def check():
    original = DUMP.read_bytes()
    case = TestCase()
    for fault, starts in (("ack lost", 1), ("resume", 0), ("complete", 0)):
        dev = HostFixture(original, fault=fault)
        if fault == "resume":
            dev.phase = 6
        elif fault == "complete":
            dev.phase = 10
            dev.data[:] = original
        assert dev.recover() == "verified_original" and dev.starts == starts
    dev = HostFixture(original)
    dev.data[:] = original
    assert dev.recover() == "already_original" and dev.starts == 0
    for fault, expected, starts in (("legacy", RuntimeError, 0), ("outside", ValueError, 0),
                                    ("start lost", RuntimeError, 1), ("timeout", TimeoutError, 1),
                                    ("reset", RuntimeError, 1), ("postcheck", RuntimeError, 1),
                                    ("failed", RuntimeError, 0), ("protected", RuntimeError, 0),
                                    ("no geometry", RuntimeError, 0), ("mismatched reads", RuntimeError, 0),
                                    ("wrong backup", ValueError, 0)):
        dev = HostFixture(original, fault=fault)
        if fault == "outside":
            dev.data[-1] ^= 1
        if fault == "failed":
            dev.phase = 11
        if fault == "mismatched reads":
            def alter_second(key, visit, reply):
                if key == (0xa1, 0, 60) and visit == 2:
                    return bytes([reply[0] ^ 1]) + reply[1:]
                return reply
            dev.fault = alter_second
        if fault == "wrong backup":
            dev.reference = bytes(dev.data)
        with case.assertRaises(expected):
            dev.recover()
        assert dev.starts == starts
    print("15 host scenarios passed. The recovery start is never repeated after an ambiguous acknowledgement.")
    dev = HostFixture(original,three=True,fault="ack lost")
    dev.data[0x74010] ^= 1
    dev.data[0x7f012] ^= 1
    assert dev.recover() == "verified_original" and dev.starts == 1
    dev = HostFixture(original,three=True)
    dev.data[0x72000] ^= 1
    with case.assertRaises(ValueError):
        dev.recover()
    assert dev.starts == 0
    for profile in (False,True):
        dev = HostFixture(original,three=profile)
        with case.assertRaises(RuntimeError):
            recover_original(dev.control,original,wait=dev.wait,progress=lambda *_:None,three=not profile)
        assert dev.starts == 0
    print("Three-sector host recovers a lost ACK, checks the complement and never confuses the two profiles.")


if __name__ == "__main__":
    check()
