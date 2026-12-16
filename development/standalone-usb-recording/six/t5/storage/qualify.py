"""Offline checks for T5 boot records, heap allocation, and maintenance replay."""

from contextlib import contextmanager
from random import Random
from struct import pack, unpack_from
from sys import argv
from types import ModuleType
from unittest.mock import patch
from zlib import crc32

from check_dsp_trace_layout import loaded_ranges
from check_master_resident_startup import BOOT_PINS, stage_peripherals
from check_recording import call, fixture, read
from extract_dsp_region import extract_region
from inspect_spi_dump import factory_word_sum
from storage import check as replay
from storage import heap, service
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

from . import arm, pair, spi


def mock_pair():
    random = Random(72550)
    code_size = 20 * 1024
    workspace = 4096
    blocks = {spi.DSP_RAM_START: random.randbytes(code_size),
              spi.DSP_RAM_START + code_size: workspace}
    arm_overlay = random.randbytes(spi.ARM_OVERLAY_END - spi.ARM_OVERLAY_START)
    arm_before = spi.T4_BIN[spi.ARM_SPI_START:spi.ARM_SPI_START + spi.ARM_STAGE_SIZE]
    arm_stage = bytearray(arm_before)
    arm_stage[-1] ^= 1
    raw = spi.extend(spi.T4_BIN, blocks, arm_stage=arm_stage, arm_overlay=arm_overlay)
    before_crc = crc32(arm_before).to_bytes(4, 'little')
    after_crc = crc32(arm_stage).to_bytes(4, 'little')
    assert spi.T4_VSB.count(before_crc) == 1
    v = pair.patch_pair(spi.T4_VSB.replace(before_crc, after_crc), raw)
    return v, raw, pair.rollback_vsb(raw), blocks, arm_stage, arm_overlay


def layout(raw, blocks, arm_stage, arm_overlay):
    stream, regions = loaded_ranges(raw)
    assert stream['entries'] == spi.BASE_STREAM['entries']
    assert any(a == spi.DSP_RAM_START and b >= spi.DSP_RAM_END for a, b in regions)
    for base, end in spi.BASE_RANGES:
        want = bytearray(extract_region(spi.T4_BIN, 2, base, end-base))
        if base <= spi.layout.HEAP < end:
            address = spi.layout.HEAP - base
            want[address:address + 4] = spi._heap_word(spi.DSP_RAM_START)
        assert extract_region(raw, 2, base, end-base) == want
    for address, block in blocks.items():
        assert extract_region(raw, 2, address, len(bytes(block))) == bytes(block)
    assert raw[spi.ARM_SPI_START:spi.ARM_SPI_START + spi.ARM_STAGE_SIZE] == arm_stage
    assert raw[spi.ARM_OVERLAY_START:spi.ARM_OVERLAY_END] == arm_overlay
    assert raw[:4096] == spi.T4_BIN[:4096] and not factory_word_sum(raw)
    assert service.differences(spi.T4_BIN, raw) == {0x55000, 0x7f000, 0x80000,
                                                    *range(0x81000, 0x87000, 4096),
                                                    0x8b000, 0x8c000}
    assert len(pair.sectors(raw)) == 39
    maximized = {spi.DSP_EXTENSION_START: Random(765).randbytes(spi.DSP_SPI_END-spi.DSP_SPI_START-32)}
    expanded = spi.extend(spi.T4_BIN, maximized, arm_overlay=arm_overlay)
    assert len(pair.sectors(expanded)) == service.LIMIT == 43
    assert extract_region(expanded, 2, spi.DSP_EXTENSION_START, len(maximized[spi.DSP_EXTENSION_START])) == maximized[spi.DSP_EXTENSION_START]
    assert extract_region(expanded, 2, spi.layout.HEAP, 4) == spi.HEAP_T4
    for bad_blocks in ({spi.DSP_RAM_END: 4}, {spi.DSP_RAM_START+2: 4},
                       {spi.DSP_RAM_START: 8, spi.DSP_RAM_START+4: 4}):
        with replay.tc.assertRaises(ValueError):
            spi.extend(spi.T4_BIN, bad_blocks)
    print('PASS 20 KiB DSP plus 4 KiB zero-fill, full 8 KiB ARM SPI overlay, 39/43 sectors')


def installer():
    path = service.UPDATER/'dsp_gui_install.py'
    module = ModuleType('t5_packaged_installer')
    exec(compile(pair.helper_source(path.read_bytes()), str(path), 'exec'), module.__dict__)
    return module


def _erases(chip):
    return [int.from_bytes(record[1:], 'big') for record in chip.events if record[0] == replay.ERASE]


@contextmanager
def profile(module, target, prior):
    with patch.object(replay, 'sectors', pair.sectors), patch.object(replay, 'install', module.install):
        with replay.profile(target, prior) as addresses:
            with patch.object(module, 'DUPLEX_SECTORS', addresses):
                yield


def install(v, target, rollback):
    module = installer()
    with profile(module, target, spi.T4_BIN):
        chip = replay.OfflineSectorNOR(spi.T4_BIN, duplex=True)
        expected = service.differences(spi.T4_BIN, target)
        assert replay.operate(chip, v, target, spi.T4_BIN) == len(expected)
        writes = _erases(chip)
        assert set(writes) == expected
        if spi.ARM_SPI_START in expected:
            assert writes[-1] == spi.ARM_SPI_START
        assert all(writes.index(a) < writes.index(0x7f000)
                   for a in expected if spi.DSP_SPI_START <= a < spi.ARM_OVERLAY_START)
        assert all(writes.index(a) > writes.index(0x7f000)
                   for a in expected if spi.ARM_OVERLAY_START <= a < spi.ARM_OVERLAY_END)
        n = chip.mutations
        assert replay.operate(chip, v, target, spi.T4_BIN) == 0 and chip.mutations == n
        print('PASS native T4 → T5, extension first, ARM stage last; repeated install makes no writes')

        for cut_at in (2, n-1):
            cut = replay.OfflineSectorNOR(spi.T4_BIN, duplex=True, cut_at=cut_at)
            with replay.tc.assertRaises(replay.SimulatedPowerLoss):
                replay.operate(cut, v, target, spi.T4_BIN)
            resumed = replay.OfflineSectorNOR(cut.data, duplex=True)
            assert replay.operate(resumed, v, target, spi.T4_BIN, restore=True)
            assert resumed.data == service.FACTORY and _erases(resumed)[0] == spi.ARM_SPI_START
            assert replay.operate(resumed, v, target, spi.T4_BIN)
            print('PASS SPI interruption', cut_at, 'full factory restore and reinstall')

    with profile(module, spi.T4_BIN, target):
        chip = replay.OfflineSectorNOR(target, duplex=True)
        assert replay.operate(chip, rollback, spi.T4_BIN, target) == len(expected)
        writes = _erases(chip)
        assert set(writes) == expected
        if spi.ARM_SPI_START in expected:
            assert writes[-1] == spi.ARM_SPI_START
        assert writes.index(0x7f000) < min(writes.index(a) for a in expected if a >= spi.DSP_SPI_START)
        assert chip.data == spi.T4_BIN
        print('PASS native T5 → T4 rollback, exact T4 BIN')


def check_heap(raw):
    # The preceding T4 fixture inlines checks over 32 KiB. Keep the generated
    # driver bounded and use the new 24 KiB reserved range as the full guard.
    regions, extra = heap.source(raw)
    regions = {a: b for a, b in regions.items() if not 0xad3a60 <= a < 0xb27150}
    regions.update(extra)
    limit = spi.DSP_RAM_START
    guard = Random(71024).randbytes(spi.DSP_RAM_END-limit)
    report = 0x4a0000
    assert unpack_from('<I', extract_region(raw, 2, spi.layout.HEAP, 4))[0] == limit-0xe00000-1
    for sizes in ((18448, 0x10000, 0x60000, 0x8000, 0x1000, 0x100, 0x20, 0x10, 0x2800) + (8,)*12,
                  (limit-0xe00000-128, 0x100, 32, 16, 8, 8, 8, 8, 8, 8),
                  (limit-0xe00000, limit-0xe00000-64, 8, 8, 8, 8)):
        program = bytearray(heap.constant(14, 0x60000) + heap.call(0xea0858))
        for i, size in enumerate(sizes):
            program += heap.constant(1, size) + heap.call(0xea0fb0, 3)
            program += heap.constant(8, report + 4*i) + heap.halfwords(0x9300)
        program += heap.readout(((report, 4*len(sizes)), (limit, len(guard))))
        program += heap.halfwords(0x6000, heap.HALT)
        assert heap.ENTRY + len(program) < 0x50000
        elf = heap.make_elf([('.main', heap.ENTRY, program), ('.reports', report, bytes(4*len(sizes))),
                             ('.guard', limit, guard)] +
                            [(f'.factory{address:x}', address, data) for address, data in regions.items()
                             if not limit <= address < spi.DSP_RAM_END])
        data = heap.run_elf(heap.SIM, heap.OPTIONS, elf, 4*len(sizes) + len(guard))
        assert data[4*len(sizes):] == guard
        alloc = unpack_from(f'<{len(sizes)}I', data)
        assert 0 in alloc and 0xe00028 in alloc
        assert all(a == 0 or 0xe00000 <= a < a + n <= limit for a, n in zip(alloc, sizes))
        print('PASS native heap 3, bytewise 24 KiB guard, allocation ends',
              tuple(hex(a + n) if a else '0' for a, n in zip(alloc, sizes)))


def check_arm():
    primary = spi.T4_BIN[spi.ARM_SPI_START:spi.ARM_SPI_START + spi.ARM_STAGE_SIZE]
    code = bytes.fromhex('2a207047')  # movs r0,#42; bx lr
    vsb, overlay = arm.link(spi.T4_VSB, primary, code)
    target = spi.extend(spi.T4_BIN, {}, arm_overlay=overlay)
    assert target[spi.ARM_SPI_START:spi.ARM_SPI_START + spi.ARM_STAGE_SIZE] == primary
    before = arm.BASE - 16
    after = arm.STAGE_END
    for case in ('accepted', 'erased', 'corrupt panel', 'corrupt main', 'controller'):
        controller = case == 'controller'
        valid = case in ('accepted', 'controller')
        external = bytearray(target)
        if case == 'erased':
            external[spi.ARM_OVERLAY_START:spi.ARM_OVERLAY_END] = spi.T4_BIN[spi.ARM_OVERLAY_START:spi.ARM_OVERLAY_END]
        elif case == 'corrupt panel':
            external[spi.ARM_OVERLAY_START + 7] ^= 0x40
        elif case == 'corrupt main':
            external[spi.ARM_OVERLAY_START + len(overlay) - 21] ^= 0x80
        cpu = fixture(vsb[256:], None)
        pb3 = []
        transactions = stage_peripherals(cpu, replay.IPL, external, pb3)
        guard = b'\xa5' * 16
        cpu.mem_write(before, guard + b'\xa5' * len(overlay) + guard)
        cpu.mem_write(BOOT_PINS, pack('<I', 8 if controller else 0))
        cpu.reg_write(UC_ARM_REG_SP, 0x20005ff8)
        cpu.emu_start(0xca05, 0xca08, count=800_000)
        assert (cpu.reg_read(UC_ARM_REG_PC), cpu.reg_read(UC_ARM_REG_R0)) == (0xca08, 1)
        assert cpu.reg_read(UC_ARM_REG_SP) == 0x20005ff8
        assert read(cpu, before, 16) == read(cpu, after, 16) == guard
        assert read(cpu, arm.MASTER_READY, 4) == pack('<I', valid and not controller)
        if controller:
            assert not pb3 and not transactions and read(cpu, arm.BASE, arm.PANEL_BYTES) == b'\xa5'*arm.PANEL_BYTES
        else:
            assert pb3 == [0, 8]
            assert transactions == [b'\x03' + spi.ARM_OVERLAY_START.to_bytes(3, 'big') + bytes(len(overlay))]
            assert read(cpu, arm.READY, 4) == pack('<I', valid)
            assert read(cpu, arm.SUPERVISED_BASE, len(primary)) == (primary if valid else bytes(len(primary)))
            if valid:
                call(cpu, arm.BASE)
                assert cpu.reg_read(UC_ARM_REG_R0) == 42
            else:
                assert read(cpu, arm.BASE, len(overlay)) == bytes(len(overlay))
    print('PASS native ARM cold load and execution, erased and corrupt panel/main wipe, Controller skips read')


def run(full=False):
    v, raw, rollback, blocks, arm_stage, arm_overlay = mock_pair()
    layout(raw, blocks, arm_stage, arm_overlay)
    pair.verify(v, raw)
    pair.verify(rollback, spi.T4_BIN, raw)
    print('PAIR', replay.HASH(v), replay.HASH(raw), replay.HASH(rollback), replay.HASH(spi.T4_BIN))
    check_heap(raw)
    if full:
        check_arm()
        replay.verify_ipl(spi.T4_VSB, v)
        replay.verify_ipl(v, rollback)
        replay.verify_ipl(v, (service.ROOT/'official/KaossDJ_v0106.vsb').read_bytes())
        install(v, raw, rollback)


if __name__ == '__main__':
    run('all' in argv[1:])
