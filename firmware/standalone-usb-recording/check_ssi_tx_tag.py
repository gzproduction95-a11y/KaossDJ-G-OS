"""Exercise the actual MCU TX packer and DSP return mask. No hardware access."""

import argparse
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack

from check_dma_capture import DMA_BANKS, ISR, dma_fixture, ssi_words
from check_dsp_mix import DUMP, DUMP_SHA, ENTRY, HALT, SIM_OPTIONS, call as dsp_call, constant, halfwords, make_elf, readout, run_elf
from check_recording import GAIN, OUTPUT, STATE, VSB_SHA, call, read
from extract_dsp_region import extract_region

STOCK = Path(__file__).resolve().parents[1] / "official/KaossDJ_v0106.vsb"
SIDE_B = (0x123456, -0x234567) * 4
GAIN_VALUE = 0x1234
TOKEN = (0x3, 0xD, 0x1, 0x7, 0x8, 0x4, 0xB, 0x2)


def decode(bank):
    halves = unpack("<16H", bank)
    payload = []
    for i in range(8):
        high, low = halves[2*i:2*i+2]
        side = i & 1
        assert high >> 14 == side and low >> 14 == side+2
        payload.append(((high & 0x3fff) << 14) | (low & 0x3fff))
    return tuple(payload)


def mcu_checks():
    firmware = STOCK.read_bytes()
    assert sha256(firmware).hexdigest() == VSB_SHA
    cpu, completed, _ = dma_fixture(firmware[256:], None)

    def native_tx(words, alternate=0):
        # The original ISR transmits the previous callback's output first.
        channel, _, _, tx0, tx2 = DMA_BANKS[alternate]
        completed.clear()
        completed.add(channel)
        interleaved = []
        for i in range(0, 8, 2):
            interleaved.extend(words[i:i+2])
            interleaved.extend(v << 8 for v in SIDE_B[i:i+2])
        cpu.mem_write(OUTPUT, pack("<16I", *(x & 0xffffffff for x in interleaved)))
        call(cpu, ISR)
        return read(cpu, STATE+tx0, 32), read(cpu, STATE+tx2, 32)

    def gained_tx(source, gain):
        # Two distinct DMA completions carry a real receive, gain and transmit pipeline.
        cpu.mem_write(GAIN+2, pack("<hh", gain, 8192))
        for channel, rx2, rx0, tx0, _ in DMA_BANKS:
            completed.clear()
            completed.add(channel)
            cpu.mem_write(STATE+rx2, ssi_words(source))
            cpu.mem_write(STATE+rx0, ssi_words(SIDE_B))
            call(cpu, ISR)
        return read(cpu, STATE+tx0, 32)

    base = [0x13579B08, -0x23456700] * 4
    a, b = native_tx(base)
    assert unpack("<2H", a[:4]) == (0x04D5, 0xB9B0)
    for side in (0, 1):
        for bit in range(32):
            altered = base.copy()
            altered[side] ^= 1 << bit
            trial, other = native_tx(altered, side)
            assert other == b
            delta = bytes(x ^ y for x, y in zip(trial, a))
            pairs = unpack("<8I", delta)
            expected = 0 if bit < 4 else (1 << (bit+12) if bit < 18 else 1 << (bit-18))
            assert pairs[side] == expected and not any(pairs[:side] + pairs[side+1:])
    for gain in (-32768, -8193, -1, 0, 1, 511, 512, GAIN_VALUE, 8192, 16383, 32767):
        words = decode(gained_tx([8192]*8, gain))
        assert all(word == ((gain << 4) & 0xfffffff) for word in words)
    gain32 = [GAIN_VALUE << 8] * 8
    plain, untouched_b = native_tx(gain32)
    marked, also_b = native_tx([word | (nibble << 4) for word, nibble in zip(gain32, TOKEN)], 1)
    assert untouched_b == also_b
    marked28, plain28 = decode(marked), decode(plain)
    assert tuple(v >> 4 for v in plain28) == tuple(v >> 4 for v in marked28)
    assert tuple(v & 15 for v in marked28) == TOKEN
    for nibble in range(16):
        normal = gained_tx([(GAIN_VALUE << 4)+nibble]*8, 512)
        assert all(word == (GAIN_VALUE << 4) + nibble for word in decode(normal))
    # A valid stock dry input and Q13 gain 512 exactly impersonate the entire
    # proposed eight-word marker, including all headers and effective PCM.
    collision = gained_tx([(GAIN_VALUE << 4) + n for n in TOKEN], 512)
    assert collision == marked
    print("MCU ISR: all 32 input bits on L/R match the native TX wire map. Diagnostic word 04D5 B9B0.")
    print("8192 input -> gain in the upper 24 bits; the regular gain marker has a zero residual nibble.")
    print("All 16 residuals occur in stock dry processing; an entire marked block equals a stock block byte-for-byte.")
    return plain28, marked28


def dsp_check(sim, plain, marked):
    raw = DUMP.read_bytes()
    assert sha256(raw).hexdigest() == DUMP_SHA
    fields = []
    expected = []
    # These two conversions model alternate board behaviors; neither asserts
    # a physical connection. Both present the same high 24 bits to the DSP.
    for payload in (plain, marked):
        for keep_residual in (True, False):
            wire = tuple((word << 4) & (0xffffffff if keep_residual else 0xffffff00) for word in payload)
            fields.extend(pack("<4I", wire[i], 0, wire[i+1], 0) for i in range(0, 8, 2))
            expected.extend((-(w & 0xffffff00)) & 0xffffffff for w in wire)
    prog = bytearray(constant(14, 0x30000) + constant(4, -256))
    for i in range(len(fields)):
        prog += constant(8, 0x400000+16*i) + dsp_call(0xE9E94A)
        prog += constant(9, 0x410000+8*i) + halfwords(0x920B, 0x920A)
    prog += readout(((0x410000, 4*len(expected)),)) + halfwords(0x6000, HALT)
    code = extract_region(raw, 2, 0xE9E94A, 12) + halfwords(0x0010)
    elf = make_elf([(".main",ENTRY,prog), (".returns",0x400000,b"".join(fields)), (".mask",0xE9E94A,code)])
    result = run_elf(sim, SIM_OPTIONS, elf, 4*len(expected))
    actual = unpack(f"<{len(expected)}I", result)
    assert list(actual) == expected and len(set(actual)) == 1
    print("Actual DSP return mask: marked/plain decode identically for both 28-bit and 24-bit modeled transport.")
    print("Before the DSP mask only the 28-bit transport model exposes the tag. Physical CPLD mapping remains unknown.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sim", required=True)
    args = parser.parse_args()
    dsp_check(args.sim, *mcu_checks())
