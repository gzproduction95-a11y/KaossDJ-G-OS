"""Compare an offline Blackfin PCM reconstruction kernel with native TM4C 1.06."""

import argparse
import random
import re
import struct
import subprocess
import tempfile
from hashlib import sha256
from pathlib import Path

from check_dsp_mix import ENTRY, HALT, call, constant, halfwords, make_elf

HERE = Path(__file__).resolve().parent
KERNEL = 0x700000


def vectors():
    gains = (-32768, -16001, -8193, -8192, -8191, -1, 0, 1, 47, 257,
             4096, 8191, 8192, 8193, 16001, 32767)
    samples = (-0x800000, -0x7fffff, -0x7ffffe, -0x400001, -8193, -8192,
               -8191, -257, -256, -33, -32, -31, -1, 0, 1, 31, 32, 33,
               255, 256, 257, 8191, 8192, 8193, 0x400001, 0x7ffffe, 0x7fffff)
    cases = [(s, g) for g in gains for s in samples]
    # Products around exact float32 ties, clipping and 24-bit truncation boundaries.
    for gain in gains:
        if not gain:
            continue
        for exponent in range(16, 38):
            center = (1 << exponent) // abs(gain)
            for delta in (-2, -1, 0, 1, 2):
                sample = center + delta
                if 0 <= sample < 0x800000:
                    cases.extend(((sample, gain), (-sample, gain)))
    randomizer = random.Random(0x106)
    cases += [(randomizer.randrange(-0x800000, 0x800000), randomizer.randrange(-32768, 32768))
              for _ in range(4096)]
    return list(dict.fromkeys(cases))


def reference(sample, gain):
    product = struct.unpack('<f', struct.pack('<f', (sample << 8) * gain))[0]
    result = min(0x7fffffff, max(-0x80000000, int(product / 8192)))
    return result >> 8


def stock_results(cases):
    # Imported here so --dsp-only can run with Python's standard library.
    from check_recording import GAIN, INPUT, OUTPUT, VSB_SHA, machine, read
    from audio_probe import call as call_arm
    vsb = (HERE.parent / 'official/KaossDJ_v0106.vsb').read_bytes()
    if sha256(vsb).hexdigest() != VSB_SHA:
        raise ValueError('unexpected TM4C image')
    cpu = machine(vsb[256:])
    results = []
    for sample, gain in cases:
        cpu.mem_write(GAIN + 2, struct.pack('<hh', gain, gain))
        cpu.mem_write(INPUT, struct.pack('<i', sample << 8) * 16)
        call_arm(cpu, 0x8100)
        results.append(struct.unpack('<i', read(cpu, OUTPUT, 4))[0] >> 8)
    return results


def run_dsp(assembler, objcopy, simulator, cases):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        obj, binary, executable = root / 'gain.o', root / 'gain.bin', root / 'fixture.elf'
        subprocess.run([assembler, '-o', obj, HERE / 'dsp_gain_reconstruction.S'], check=True)
        subprocess.run([objcopy, '-O', 'binary', '-j', '.text', obj, binary], check=True)
        # Entries and registers belong to this offline harness only.
        program = bytearray(constant(14, 0x1e000))
        for sample, gain in cases:
            program.extend(constant(1, gain))
            program.extend(call(KERNEL, sample))
            program.extend(halfwords(0xf800))  # DBG R0
        program.extend(halfwords(0x6000, HALT))
        kernel = binary.read_bytes()
        if ENTRY + len(program) > KERNEL:
            raise ValueError('fixture and kernel would overlap')
        executable.write_bytes(make_elf([('.fixture', ENTRY, program), ('.kernel', KERNEL, kernel)]))
        proc = subprocess.run([simulator, '--model=bf527', '--environment=virtual', executable],
                              capture_output=True, check=True, text=True, timeout=45)
        words = re.findall(r'^DBG : R0 = 0x([0-9a-f]+)$', proc.stdout, re.MULTILINE)
    return [struct.unpack('>i', bytes.fromhex(word))[0] for word in words], len(kernel)


def check_relative_calls(simulator):
    # Both routines return 47 in R0. A broken immediate decoder can send a
    # valid relative CALL outside the fixture and leave the simulator spinning.
    with tempfile.TemporaryDirectory() as tmp:
        for distance in (32, -32):
            displacement = (distance // 2) & 0xffffff
            caller = halfwords(0xe300 | (displacement >> 16), displacement & 0xffff,
                               0xf800, 0x6000, HALT)
            target = halfwords(0x6178, 0x0010)  # R0 = 47; RTS
            path = Path(tmp) / 'relative-call.elf'
            path.write_bytes(make_elf([('.caller', ENTRY, caller), ('.target', ENTRY + distance, target)]))
            proc = subprocess.run([simulator, '--model=bf527', '--environment=virtual', path],
                                  capture_output=True, check=True, text=True, timeout=3)
            if proc.stdout.strip() != 'DBG : R0 = 0x0000002f':
                raise ValueError(f'GNU simulation failed the {distance:+d}-byte CALL check')


def check(cases, name, actual):
    if len(cases) != len(actual):
        raise ValueError(f'{name} emitted {len(actual)} words for {len(cases)} cases')
    for (sample, gain), got in zip(cases, actual):
        expected = reference(sample, gain)
        if got != expected:
            raise ValueError(f'{name} sample={sample} gain={gain}: {got} instead of {expected}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--assembler', required=True)
    parser.add_argument('--objcopy', required=True)
    parser.add_argument('--sim', required=True)
    parser.add_argument('--dsp-only', action='store_true')
    args = parser.parse_args()
    cases = vectors()
    check_relative_calls(args.sim)
    output, size = run_dsp(args.assembler, args.objcopy, args.sim, cases)
    check(cases, 'Blackfin', output)
    print(f'{len(cases)} Blackfin results matched the float32 reference ({size} kernel bytes).')
    if not args.dsp_only:
        actual = stock_results(cases)
        check(cases, 'stock MCU', actual)
        assert actual == output
        print(f'{len(cases)} stock Cortex-M4 results also matched the Blackfin result bit for bit (upper 24 bits).')
