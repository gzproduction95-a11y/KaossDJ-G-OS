"""Compare the real i386 single-block transfer with Swift, using synthetic MIDI replies."""
from collections import Counter, deque
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack, unpack_from
from subprocess import check_output
import sys

from unicorn import UC_ARCH_X86, UC_HOOK_CODE, UC_MODE_32, Uc
from unicorn.x86_const import UC_X86_REG_EAX, UC_X86_REG_EIP, UC_X86_REG_ESP

from legacy_encoder_probe import legacy_thin

PREFIX = bytes.fromhex("f0 42 23 00 01 28")
RECEIVER, FILE, FILE_BUF, MIDI_BUF, STACK = 0x10100, 0x10200, 0x11000, 0x12000, 0x1ff00
RETURN = 0x9f00
SEND = {0x4a25, 0x4cf9, 0x4fc5, 0x52ff, 0x5380}
RECEIVE = {0x4a5a, 0x4d2e, 0x4ffa, 0x53c3, 0x54dd}
UI = {0x5042, 0x5057, 0x5109, 0x54b0, 0x557a, 0x558f}


class LegacyTransfer:
    def __init__(self, thin, vsb, profile, packet_size, fill, minor):
        self.vsb = vsb
        self.offset = 0
        width = 2 if profile == 0 else 4
        length_digits = [(packet_size >> (7 * shift)) & 127 for shift in reversed(range(width))]
        self.capability = [profile, *length_digits, 2 if fill else 0]
        self.minor = minor
        self.sent = []
        self.replies = deque()
        self.cpu = Uc(UC_ARCH_X86, UC_MODE_32)
        self.cpu.mem_map(0x1000, 0xa000)
        self.cpu.mem_write(0x1000, thin[:0x7000])
        self.cpu.mem_write(0x9041, b"\xd9\xee\xc3")  # fldz; ret (progress display)
        self.cpu.mem_map(0x10000, 0x10000)
        self.cpu.mem_write(RECEIVER + 0x50, pack("<II", FILE_BUF, MIDI_BUF))
        self.cpu.mem_write(STACK, pack("<IIII", RETURN, RECEIVER, 0, FILE))
        self.cpu.hook_add(UC_HOOK_CODE, self.stub, begin=0x9046, end=0x9073)

    def reply(self, opcode, content):
        self.replies.append(PREFIX + bytes([opcode, *content, 0xf7]))

    def capture(self, cpu, address, length):
        frame = bytes(cpu.mem_read(address, length))
        assert frame[:6] == PREFIX and frame[-1] == 0xf7, frame.hex()
        self.sent.append(frame)
        opcode = frame[6]
        if opcode == 0:
            self.reply(1, self.capability)
        elif opcode == 2:
            self.reply(3, [1, self.minor])
        elif opcode in (4, 6, 8):
            if len(self.sent) == 4:
                self.reply(0x13, [0, 1, 0, 2])
            self.reply(5, [0])
        else:
            raise AssertionError(f"Unexpected MIDI opcode {opcode:#x}")

    def stub(self, cpu, address, _length, _data):
        sp = cpu.reg_read(UC_X86_REG_ESP)
        ret, a, b, c, d, e = unpack("<6I", cpu.mem_read(sp, 24))
        result = 0
        if address == 0x9046:  # objc_msgSend
            if ret == 0x48d2:
                # Same ABI, so tail-call the legacy GetBlockInfo implementation.
                cpu.reg_write(UC_X86_REG_EIP, 0x3ebc)
                return
            if ret in SEND:
                self.capture(cpu, c, d)
                result = 1
            elif ret in RECEIVE:
                reply = self.replies.popleft()
                cpu.mem_write(c, reply + bytes(d - len(reply)))
                result = 1
            elif ret in {0x3ef8, 0x512f}:
                data = self.vsb[self.offset:self.offset + d]
                self.offset += len(data)
                cpu.mem_write(c, data)
                cpu.mem_write(e, pack("<I", len(data)))
                result = 1
            elif ret in {0x408c, 0x40b2, 0x413a, 0x4e0a, 0x55d3, 0x55f7}:
                if d == 1:
                    self.offset = c
                elif d == 2:
                    self.offset = len(self.vsb)
                else:
                    assert d == 0
                    self.offset += c
                result = self.offset
            else:
                assert ret in UI, f"Unhandled Objective-C call from {ret:#x}"
        elif address == 0x905a:  # sprintf
            cpu.mem_write(a, b"\0")
        elif address == 0x9064:  # bcopy
            cpu.mem_write(b, bytes(cpu.mem_read(a, c)))
        elif address == 0x9069:  # memset
            cpu.mem_write(a, bytes([b & 255]) * c)
            result = a
        else:
            assert address == 0x9073, f"Unexpected symbol stub {address:#x}"  # NSLog
        cpu.reg_write(UC_X86_REG_EAX, result)
        cpu.reg_write(UC_X86_REG_ESP, sp + 4)
        cpu.reg_write(UC_X86_REG_EIP, ret)

    def run(self):
        self.cpu.reg_write(UC_X86_REG_ESP, STACK)
        self.cpu.emu_start(0x489a, RETURN, timeout=10_000_000, count=8_000_000)
        assert self.cpu.reg_read(UC_X86_REG_EIP) == RETURN
        assert self.cpu.reg_read(UC_X86_REG_EAX) == 1, [frame.hex() for frame in self.sent[-3:]]
        assert self.offset == len(self.vsb) and not self.replies
        return self.sent


def decode_lengths(transcript):
    position = 0
    frames = []
    while position < len(transcript):
        length, = unpack_from("<H", transcript, position)
        position += 2
        assert 8 <= length <= len(transcript) - position
        frames.append(transcript[position:position + length])
        position += length
    return frames


def test(legacy, path, fixture):
    vsb = path.read_bytes()
    assert sha256(vsb).hexdigest() == "a15e48a3926e47bcb90dae2f6b2657a8adde3b102c687e0efabbba115156a2e5"
    thin = legacy_thin(legacy)
    scenarios = [(0, 64, False, 5), (1, 64, True, 5), (1, 1024, False, 5), (1, 1024, True, 6)]
    for profile, size, fill, minor in scenarios:
        old = LegacyTransfer(thin, vsb, profile, size, fill, minor).run()
        new = decode_lengths(check_output([str(fixture.resolve()), str(path), str(profile),
                                           str(size), str(int(fill)), str(minor)]))
        assert len(old) == len(new), (len(old), len(new))
        for index, (before, after) in enumerate(zip(old, new)):
            assert before == after, (index, before.hex(), after.hex())
        opcodes = Counter(frame[6] for frame in old)
        assert opcodes[0] == 1 and opcodes[2] == 1
        if minor == 5:
            assert opcodes[4] == 1 and opcodes[6] + opcodes[8] == (len(vsb) - 256) // size
            assert bool(opcodes[8]) == fill
        else:
            assert len(old) == 2
        print(f"Protocol {profile}, {size} B, fill={int(fill)}, device 1.0{minor}: "
              f"{len(old)} byte-identical outgoing frames "
              f"(opcode counts: {', '.join(f'{key:02x}={count}' for key, count in sorted(opcodes.items()))}).")
        if minor == 5:
            print(f"  Version {old[1].hex(' ')} | start {old[2].hex(' ')} | last opcode {old[-1][6]:02x}.")
    print("Legacy file-header parser, reply parser and transfer instructions executed; MIDI replies, file I/O and UI were simulated.")


if __name__ == "__main__":
    test(*(Path(value) for value in sys.argv[1:]))
