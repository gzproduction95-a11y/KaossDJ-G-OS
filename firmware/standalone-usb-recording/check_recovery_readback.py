"""Boot the archived MCU diagnostic against damaged copies of the DSP backup. Simulated reads only."""
from hashlib import sha256

from build_spi_diagnostic import USB_CONFIG, diagnostic_layout, standalone_chord
from check_dsp_mix import DUMP, DUMP_SHA
from check_early_spi_boot import SERVICE_FLAG, trace_start
from check_ep0 import enumerate_device, request
from check_integrated import USB_RESET
from check_recording import HERE, VSB_SHA, read
from read_spi_diagnostic import read_block, read_identity

SECTOR = 0x70000
SIZE = 4096
EXPECTED_ID = bytes.fromhex("c2 20 15")
KDJ3 = "KaossDJ_1.06_Standalone_SPI_Early_Registers_OFFLINE.vsb"
KDJ3_SHA = "f602fc6b9d301bf9b44d3a3a814944eb3bd49e90a441c8e396b3b7aec2c368bd"


def check():
    source = (HERE.parent / "official" / "KaossDJ_v0106.vsb").read_bytes()
    assert sha256(source).hexdigest() == VSB_SHA
    original = DUMP.read_bytes()
    assert sha256(original).hexdigest() == DUMP_SHA
    candidate = (HERE / KDJ3).read_bytes()
    assert sha256(candidate).hexdigest() == KDJ3_SHA
    _, (boot, code), _, _, _ = diagnostic_layout(source[256:], standalone=True, registers=True, early_keys=True)
    assert code.count(b"\x30\xbf") == 1
    wait = boot + code.index(b"\x30\xbf")
    keys = standalone_chord(source[256:])
    for label, target, pa, ph in (("route sector erased", SECTOR, 0, 1),
                                  ("first DSP sector erased", 0, 1, 0)):
        image = bytearray(original)
        assert image[target:target+SIZE] != b"\xff" * SIZE
        image[target:target+SIZE] = b"\xff" * SIZE
        inputs = {(0x40004000, 8): pa, (0x40027000, 32): ph}
        pipe, levels, _, _, transactions = trace_start(
            candidate[256:], keys, False, wait, flash_image=bytes(image), identity=EXPECTED_ID,
            stuck_clocks=inputs)
        assert levels == [0] and read(pipe.cpu, SERVICE_FLAG, 1) == b"\x53"
        pipe.interrupt(bus_status=USB_RESET)
        enumerate_device(pipe, USB_CONFIG)

        def control(*args):
            return pipe.transfer(request(*args))

        assert read_identity(control) == (b"KDJ3", EXPECTED_ID)
        # Each pass also checks adjacent bytes. Every SPI command must be a read.
        start, end = max(0, target - 16), target + SIZE + 16
        for _ in range(2):
            sampled = b"".join(read_block(control, off, min(60, end-off))
                               for off in range(start, end, 60))
            assert sampled == image[start:end] and sampled != original[start:end]
        assert {packet[0] for packet in transactions} == {0x03, 0x9f}
        print(f"{label}: two matching USB readbacks including edges, PA3={pa}, PH5={ph}.")
    print("MCU-only recovery entry can inspect the modeled failure; no erase, program or physical recovery tested.")


if __name__ == "__main__":
    check()
