"""Compare only the original i386 packer instructions against the modern Swift updater."""
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack_from
from subprocess import check_output
import sys

from unicorn import UC_ARCH_X86, UC_MODE_32, Uc
from unicorn.x86_const import UC_X86_REG_EAX, UC_X86_REG_EIP, UC_X86_REG_ESP

PACKER = 0x67d9
PACKER_END = 0x68a6
RETURN = 0x6f00
INPUT, OUTPUT, CHECKSUM, STACK = 0x10000, 0x11000, 0x12000, 0x13f00
SIZES = (64, 128, 256, 512, 1024)


def legacy_thin(path):
    fat = path.read_bytes()
    assert sha256(fat).hexdigest() == "541adb56e72b679afd8c15699225fadd13712efb754d68a302c35cdc034e4129"
    magic, count = unpack_from(">II", fat)
    assert magic == 0xcafebabe
    slices = [unpack_from(">IIIII", fat, 8 + 20 * i) for i in range(count)]
    _, _, offset, size, _ = next(item for item in slices if item[0] == 7)
    return fat[offset:offset + size]


def legacy_packer(path):
    thin = legacy_thin(path)
    # i386 __TEXT starts at VA 0x1000 and file offset 0 in this exact binary.
    code = thin[PACKER - 0x1000:PACKER_END - 0x1000]
    assert code[:3] == b"\x55\x89\xe5" and code[-1] == 0xc3
    return code


def emulate(cpu, raw):
    cpu.mem_write(INPUT, raw)
    cpu.mem_write(OUTPUT, bytes([0xa5]) * 0x800)
    cpu.mem_write(STACK, pack("<IIIII", RETURN, INPUT, OUTPUT, len(raw), CHECKSUM))
    cpu.reg_write(UC_X86_REG_ESP, STACK)
    cpu.emu_start(PACKER, RETURN, timeout=2_000_000, count=100_000)
    assert cpu.reg_read(UC_X86_REG_EIP) == RETURN
    size = cpu.reg_read(UC_X86_REG_EAX)
    return bytes(cpu.mem_read(OUTPUT, size)), bytes(cpu.mem_read(CHECKSUM, 1))


def test(legacy, source, swift_fixture):
    vsb = source.read_bytes()
    assert sha256(vsb).hexdigest() == "a15e48a3926e47bcb90dae2f6b2657a8adde3b102c687e0efabbba115156a2e5"
    payload = vsb[256:]
    transcript = check_output([str(swift_fixture.resolve()), str(source)])
    position = 0
    cpu = Uc(UC_ARCH_X86, UC_MODE_32)
    cpu.mem_map(0x6000, 0x1000)
    cpu.mem_write(PACKER, legacy_packer(legacy))
    cpu.mem_map(0x10000, 0x4000)
    checked = 0
    for size in SIZES:
        for offset in range(0, len(payload), size):
            index = offset // size
            length, = unpack_from("<H", transcript, position)
            position += 2
            frame = transcript[position:position + length]
            position += length
            assert frame[:7] == bytes.fromhex("f0 42 23 00 01 28 06") and frame[-1] == 0xf7
            assert tuple(frame[7:11]) == tuple((index >> bit) & 0x7f for bit in (21, 14, 7, 0))
            encoded, checksum = emulate(cpu, payload[offset:offset + size])
            assert frame[11:-1] == encoded + checksum, (size, index)
            checked += 1
        print(f"{size} B packets: {len(payload) // size} legacy x86 encoder matches.")
    assert position == len(transcript) and checked == 1364
    stale, _ = emulate(cpu, bytes(range(7)))
    assert len(stale) == 9 and stale[-1] == 0xa5
    print(f"{checked} real-stock packets match in payload encoding and checksum.")
    print("Legacy 7-byte edge case left an extra byte untouched; no supported stock packet size is a multiple of 7.")
    print("Scope: isolated encoder only, not the full updater, device exchange, or flashing.")


if __name__ == "__main__":
    test(*(Path(value) for value in sys.argv[1:]))
