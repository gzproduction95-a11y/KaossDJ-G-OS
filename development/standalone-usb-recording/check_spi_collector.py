"""Exercise the Mac SPI collector with read-only synthetic USB responses."""

from collections import Counter
from contextlib import redirect_stdout
from hashlib import sha256, shake_256
from io import BytesIO, StringIO
import json
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch
from zipfile import ZipFile

from read_spi_diagnostic import (
    CHUNK_BYTES, DEVICE_IN, RANGE_BYTES, READ_FLASH, READ_ID, SAMPLE_OFFSETS,
    capture, capture_unidentified, main as reader_main, read_diagnostic, read_identity,
    repeated_capture, save_new,
)

DATA = shake_256(b"KAOSS SPI test data").digest(RANGE_BYTES)


class Device:
    def __init__(self, data=DATA, chip=bytes(3), signature=b"KDJ3"):
        self.data, self.chip, self.signature = data, chip, signature
        self.fault = None
        self.calls = Counter()

    def read(self, kind, code, lo, hi, length):
        assert kind == DEVICE_IN
        offset = hi << 16 | lo
        key = (code, offset, length)
        self.calls[key] += 1
        if code == READ_ID:
            reply = self.signature + self.chip + b"\0" + pack("<8I", 199, 2, 8, 194, 13, 207, 4353, 130)
        else:
            assert code == READ_FLASH and 0 < length <= CHUNK_BYTES
            reply = self.data[offset:offset + length]
        reply = reply[:length]
        return self.fault(key, self.calls[key], reply) if self.fault else reply


class CollectorTests(TestCase):
    def test_unidentified_archive(self):
        for chip in (bytes(3), b"\xff" * 3):
            dev = Device(chip=chip)
            with self.assertRaises(RuntimeError):
                read_identity(dev.read)
            archive, metadata = capture_unidentified(dev.read, lambda *_: None)
            with ZipFile(BytesIO(archive)) as opened:
                self.assertEqual(opened.read("unidentified-spi.bin"), DATA)
                self.assertEqual(json.loads(opened.read("capture.json")), metadata)
            self.assertIs(metadata["chip_identity_verified"], False)
            self.assertEqual(metadata["jedec_id"], chip.hex(" "))
            self.assertEqual(metadata["sha256"], sha256(DATA).hexdigest())
            self.assertEqual(metadata["read_sizes"], [60, 59])
            self.assertEqual(len(metadata["snapshot"]["samples"]), 4)
            with TemporaryDirectory() as folder:
                output = Path(folder) / "unidentified.zip"
                save_new(output, archive)
                with self.assertRaises(FileExistsError):
                    save_new(output, b"new")
                self.assertEqual(output.read_bytes(), archive)

    def test_identified_capture_compatible(self):
        dev = Device(chip=bytes.fromhex("ef4014"))
        identity = read_identity(dev.read)
        self.assertEqual(capture(dev.read, identity, lambda *_: None), DATA)
        with self.assertRaises(RuntimeError):
            capture_unidentified(dev.read, lambda *_: None)
        with self.assertRaises(RuntimeError):
            capture_unidentified(Device(signature=b"KDJ1").read, lambda *_: None)

    def test_blank_constant_and_alias(self):
        for block in (b"\0", b"\xff", b"\xc7", DATA[:60], DATA[:73], DATA[:1024]):
            with self.subTest(block_length=len(block)):
                tiled = (block * (RANGE_BYTES // len(block) + 1))[:RANGE_BYTES]
                with self.assertRaises(RuntimeError):
                    capture_unidentified(Device(tiled).read, lambda *_: None)
        self.assertFalse(repeated_capture(bytes(RANGE_BYTES - 1) + b"x"))

    def test_sample_errors_preserve_both_passes(self):
        dev = Device()
        def fault(key, count, reply):
            if key == (READ_FLASH, SAMPLE_OFFSETS[0], 60) and count == 1:
                raise RuntimeError("first read failed")
            if key == (READ_FLASH, SAMPLE_OFFSETS[1], 60) and count == 2:
                return reply[:-1]
            if key == (READ_FLASH, SAMPLE_OFFSETS[2], 60) and count == 2:
                return bytes(60)
            return reply
        dev.fault = fault
        report = read_diagnostic(dev.read)
        self.assertIn("sample_error", report)
        first, second, mismatch, matched = report["samples"].values()
        self.assertNotIn("bytes", first)
        self.assertIn("repeat_bytes", first)
        self.assertIn("bytes", second)
        self.assertNotIn("repeat_bytes", second)
        self.assertIs(mismatch["matched"], False)
        self.assertIs(matched["matched"], True)
        # Check the actual CLI exit status as well as the retained JSON evidence.
        def mismatch_only(key, count, reply):
            if key == (READ_FLASH, 0, 60) and count == 2:
                return bytes(60)
            return reply
        for inject_fault, expected_code in ((fault, 1), (mismatch_only, 1), (None, 0)):
            device = Device()
            device.fault = inject_fault
            with patch("read_spi_diagnostic.USBConnection") as connection, redirect_stdout(StringIO()) as log:
                connection.return_value.__enter__.return_value.control = device.read
                if expected_code:
                    with self.assertRaises(SystemExit) as exited:
                        reader_main(["--registers"])
                    self.assertEqual(exited.exception.code, expected_code)
                else:
                    reader_main(["--registers"])
            self.assertEqual(len(json.loads(log.getvalue())["samples"]), 4)

    def test_reject_unstable_reads(self):
        def shifted_second_pass(key, _count, reply):
            if key == (READ_FLASH, 59, 59):
                return DATA[60:119]
            return reply
        def stable_but_changed_after_preflight(key, count, reply):
            if key == (READ_FLASH, 0, 60) and count < 3:
                return DATA[1:61]
            return reply
        def missing_block(key, _count, reply):
            return b"" if key == (READ_FLASH, 180, 60) else reply
        def changed_id(key, count, reply):
            if key == (READ_ID, 0, 8) and count > 1:
                return b"KDJ3\xff\xff\xff\0"
            return reply
        for fault in (shifted_second_pass, stable_but_changed_after_preflight, missing_block, changed_id):
            with self.subTest(fault=fault.__name__):
                dev = Device()
                dev.fault = fault
                with self.assertRaises(RuntimeError):
                    capture_unidentified(dev.read, lambda *_: None)


if __name__ == "__main__":
    main()
