"""Check read-only loading of the Master code from the archived flash, in memory."""
from struct import pack, pack_into
from zlib import crc32

from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

from check_automatic_master import LOCAL_CODE, SENDER_CODE, STAGE_READY, UART_DEFINES
from check_recording import assemble, fixture, read
from check_spi_read import install_spi
from check_trace_uart_mailbox import CODE
from inspect_spi_dump import blackfin_boot_candidate, factory_word_sum

STAGE_SECTOR = 0x80000
SECTOR_BYTES = 4096
LOADER = 0x20005c00


def linked_stage():
    payload = bytearray()
    for address, source in ((CODE, "master_session_rx.S"), (LOCAL_CODE, "master_session_audio.S"),
                            (SENDER_CODE, "master_session_tx.S")):
        at = address - CODE
        assert len(payload) <= at
        payload += bytes(at-len(payload)) + assemble(source, UART_DEFINES)
    assert CODE + len(payload) < LOADER
    return bytes(payload)


def add_stage(factory, payload):
    """Build a model image using only an erased sector of the archived SPI."""
    end = STAGE_SECTOR + SECTOR_BYTES
    assert factory[STAGE_SECTOR:end] == b"\xff" * SECTOR_BYTES
    assert factory_word_sum(factory) == 0 and len(payload) <= SECTOR_BYTES-2
    image = bytearray(factory)
    image[STAGE_SECTOR:STAGE_SECTOR+len(payload)] = payload
    pack_into("<H", image, end-2, 0)
    pack_into("<H", image, end-2, -factory_word_sum(image) & 0xffff)
    assert factory_word_sum(image) == 0
    assert image[:STAGE_SECTOR] == factory[:STAGE_SECTOR] and image[end:] == factory[end:]
    assert blackfin_boot_candidate(image, 0) == blackfin_boot_candidate(factory, 0)
    return bytes(image)


def check_loader(stock, factory):
    payload = linked_stage()
    model = add_stage(factory, payload)
    layout = {"SOURCE": STAGE_SECTOR, "BASE": CODE, "LENGTH": len(payload), "CRC": crc32(payload),
              "READY": STAGE_READY}
    loader = assemble("master_stage_loader.S", tuple(f"MASTER_STAGE_{k}={v:#x}" for k, v in layout.items()))
    expected_reads = [b"\x03" + (STAGE_SECTOR+i).to_bytes(3, "big") + bytes(min(256, len(payload)-i))
                      for i in range(0, len(payload), 256)]

    def run(image, accepted):
        cpu = fixture(stock, None)
        _, transactions = install_spi(cpu, flash=image)
        cpu.mem_write(LOADER, loader)
        cpu.mem_write(STAGE_READY, pack("<I", 0xa5a5a5a5))
        guard = b"\xcc" * 8
        cpu.mem_write(CODE-8, guard + b"\xaa" * len(payload) + guard)
        cpu.reg_write(UC_ARM_REG_LR, 0x10001)
        cpu.reg_write(UC_ARM_REG_SP, 0x20005ff8)
        cpu.emu_start(LOADER | 1, 0x10000, timeout=2_000_000, count=250_000)
        assert cpu.reg_read(UC_ARM_REG_PC) == 0x10000
        assert cpu.reg_read(UC_ARM_REG_R0) == accepted
        assert read(cpu, STAGE_READY, 4) == pack("<I", accepted)
        assert transactions == expected_reads
        expected = payload if accepted else bytes(len(payload))
        assert read(cpu, CODE-8, len(payload)+16) == guard + expected + guard
        return read(cpu, CODE, len(payload))

    loaded = run(model, 1)
    run(factory, 0)
    for offset in (0, len(payload)//2, len(payload)-1):
        broken = bytearray(model)
        broken[STAGE_SECTOR+offset] ^= 1
        run(bytes(broken), 0)
    print(f"Loaded {len(loaded)} ARM bytes through {len(expected_reads)} native SPI read transactions; "
          "erased and corrupted payloads failed closed, with the DSP boot stream unchanged.")
    return loaded
