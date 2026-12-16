"""Model interrupted restores of the backed-up DSP route sector. No device interface."""

from hashlib import sha256
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "incoming/KAOSS-DJ_SPI_000000-0EFFFF_c22015.bin"
DIGEST = "efc8c62bd4dec34561f5abf87ceaa9c6a5e722b646eb52692f507184c2ae0a45"
START = 0x70000
SIZE = 4096
PAGE = 256


def restore(image, original):
    if sha256(original).hexdigest() != DIGEST:
        raise ValueError("backup identity mismatch")
    if image[:START] != original[:START] or image[START + SIZE:] != original[START + SIZE:]:
        raise ValueError("damage outside modeled sector")
    saved = original[START:START + SIZE]
    if image[START:START + SIZE] == saved:
        return
    image[START:START + SIZE] = b"\xff" * SIZE
    for pos in range(0, SIZE, PAGE):
        current = image[START + pos:START + pos + PAGE]
        page = bytes(old & value for old, value in zip(current, saved[pos:pos + PAGE]))
        image[START + pos:START + pos + PAGE] = page
    assert image == original


def check(original):
    saved = original[START:START + SIZE]
    # Non-bootable synthetic edit. Exercise 0->1 and 1->0 transitions.
    candidate = bytes(value ^ 0xa5 for value in saved)
    states = [saved, candidate, b"\xff" * SIZE, bytes(SIZE)]
    for desired in (candidate, saved):
        for page in range(SIZE // PAGE):
            for partial in (0, 1, PAGE // 2, PAGE - 1):
                count = page * PAGE + partial
                states.append(desired[:count] + b"\xff" * (SIZE - count))
        # An erase interrupted mid-cycle may leave a non-prefix bit pattern.
        states.append(bytes(v | mask for v, mask in zip(desired, (b"\x55\xaa" * (SIZE // 2)))))
    for sector in states:
        image = bytearray(original)
        image[START:START + SIZE] = sector
        restore(image, original)
        restore(image, original)
        assert image == original
    corrupt_backup = bytearray(original)
    corrupt_backup[0] ^= 1
    for image, backup in ((bytearray(corrupt_backup), original), (bytearray(original), corrupt_backup)):
        before = bytes(image)
        try:
            restore(image, backup)
        except ValueError:
            assert image == before
        else:
            raise AssertionError("identity/range check accepted a bad input")
    print(f"{len(states)} sector states recovered byte-for-byte; repeated restore was idempotent.")
    print("Rejected corrupted backup and out-of-sector damage before any modeled erase.")
    print("Memory-only NOR model. The MCU recovery entry, write access and physical fault domain are separate.")


if __name__ == "__main__":
    check(SOURCE.read_bytes())
