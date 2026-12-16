"""Extend the existing CRC-checked Standalone cold read to load panel code."""

from struct import pack, pack_into
from zlib import crc32

from check_master_resident_startup import LOADER, READY as MASTER_READY, SUPERVISED_BASE
from check_recording import assemble
from inspect_spi_dump import factory_word_sum

from . import spi


BASE = 0x20004370
READY = 0x200049f0
SUCCESS = 0xd318
RETURN = 0xd322
SLOT_SIZE = 128
PANEL_BYTES = READY - BASE
STAGE_END = SUPERVISED_BASE + spi.ARM_STAGE_SIZE


def _offset(address):
    return 256 + address - 0x5000


def loader(source, address, payload):
    return assemble('master_stage_loader.S', (
        'MASTER_STAGE_SINGLE_READ', f'MASTER_STAGE_SOURCE={source:#x}',
        f'MASTER_STAGE_READY={MASTER_READY:#x}', f'MASTER_STAGE_BASE={address:#x}',
        f'MASTER_STAGE_LENGTH={len(payload)}', f'MASTER_STAGE_CRC={crc32(payload):#x}',
    ))


def link(vsb, stage, overlay):
    """Retarget T4's one native cold read, keeping its six-channel success hook.

    The panel marker is part of the verified bytes. Panel hooks must check both
    the existing master readiness word and the new panel marker against 1.
    """
    if not __debug__:
        raise RuntimeError('ARM stage verification requires assertions')
    if len(stage) != spi.ARM_STAGE_SIZE or not 0 < len(overlay) <= PANEL_BYTES:
        raise ValueError('Invalid ARM main stage or panel overlay size')
    old_stage = spi.T4_BIN[spi.ARM_SPI_START:spi.ARM_SPI_START + spi.ARM_STAGE_SIZE]
    old_body = loader(spi.ARM_SPI_START, SUPERVISED_BASE, old_stage)
    combined = bytes(overlay).ljust(PANEL_BYTES, b'\0') + pack('<I', 1)
    combined = combined.ljust(SUPERVISED_BASE - BASE, b'\0') + bytes(stage)
    assert BASE + len(combined) == STAGE_END
    new_body = loader(spi.ARM_OVERLAY_START, BASE, combined)
    assert len(old_body) == len(new_body) == SLOT_SIZE
    branch = slice(SUCCESS - LOADER, RETURN - LOADER)
    assert old_body[branch] == new_body[branch] == bytes.fromhex('0120c8f80000bde8f081')
    expected = spi.T4_VSB[_offset(LOADER):_offset(LOADER) + SLOT_SIZE]
    assert expected[:branch.start] == old_body[:branch.start]
    assert expected[branch.stop:] == old_body[branch.stop:]
    assert vsb[_offset(LOADER):_offset(LOADER) + SLOT_SIZE] == expected
    body = new_body[:branch.start] + expected[branch] + new_body[branch.stop:]
    output = bytearray(vsb)
    output[_offset(LOADER):_offset(LOADER) + len(body)] = body
    pack_into('<H', output, 270, 0)
    pack_into('<H', output, 270, -factory_word_sum(output[256:]) & 0xffff)
    assert not factory_word_sum(output[256:])
    return bytes(output), combined
