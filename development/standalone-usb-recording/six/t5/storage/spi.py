"""Link the T5 DSP extension and optional main MCU stage into a pinned T4 image."""

from hashlib import sha256
from struct import pack, pack_into

from check_dsp_trace_layout import header, loaded_ranges
from extract_dsp_region import extract_region
from inspect_spi_dump import (
    BLACKFIN_FILL, BLACKFIN_HEADER, BLACKFIN_IGNORE,
    blackfin_boot_candidate, factory_word_sum,
)
from storage import layout, service


T4_DIR = layout.BASE.parent / 'DualDeck-T4'
T4_BIN_PATH = T4_DIR / 'DualDeck_T4_DSP.bin'
T4_VSB_PATH = T4_DIR / 'KaossDJ_1.06_DualDeck_T4.vsb'
T4_BIN = T4_BIN_PATH.read_bytes()
T4_VSB = T4_VSB_PATH.read_bytes()
assert sha256(T4_BIN).hexdigest() == 'f964698aad7a014b5a16a449fef7ff8763dd8d974009eb6b0b4c5fd01b113648'
assert sha256(T4_VSB).hexdigest() == 'b655faf9a2a353c039a0d94f0231e17c3715f85b08be09b5085b8fa34ddc773b'

DSP_RAM_START, DSP_RAM_END = 0xe72000, layout.LOW
DSP_EXTENSION_START, DSP_EXTENSION_END = 0xcc0000, 0xd00000
DSP_SPI_START, DSP_SPI_END = 0x81000, 0x8b000
ARM_SPI_START, ARM_STAGE_SIZE, ARM_SPI_END = 0x80000, 4092, DSP_SPI_START
ARM_OVERLAY_START, ARM_OVERLAY_END = DSP_SPI_END, 0x8d000
FACTORY_HEAP_BASE = 0xe00000
BASE_STREAM, BASE_RANGES = loaded_ranges(T4_BIN)
FINAL_AT = BASE_STREAM['end_exclusive'] - BLACKFIN_HEADER.size
FINAL = header(0x8001, 0xffa00000, 0)
SKIP = header(1 | BLACKFIN_IGNORE, 0, DSP_SPI_START - FINAL_AT - BLACKFIN_HEADER.size)
HEAP_T4 = pack('<I', DSP_RAM_END - FACTORY_HEAP_BASE - 1)
assert FINAL_AT == 0x7ffe8
assert T4_BIN[FINAL_AT:FINAL_AT + len(FINAL)] == FINAL
assert T4_BIN[DSP_SPI_START:ARM_OVERLAY_END] == service.FACTORY[DSP_SPI_START:ARM_OVERLAY_END]
assert T4_BIN[DSP_SPI_START:ARM_OVERLAY_END] == b'\xff' * (ARM_OVERLAY_END-DSP_SPI_START)


def _accept_address(address, end):
    return (DSP_RAM_START <= address < end <= DSP_RAM_END or
            DSP_EXTENSION_START <= address < end <= DSP_EXTENSION_END)


def _heap_word(first_heap_block):
    return pack('<I', first_heap_block - FACTORY_HEAP_BASE - 1)


def _new_records(blocks):
    """Emit nonoverlapping ordinary LOAD or zero-FILL records in reserved RAM."""
    last = 0
    first_heap_block = DSP_RAM_END
    result = bytearray()
    for address, payload in sorted(blocks.items()):
        if type(payload) is int:
            length = payload
            data = b''
        else:
            if not isinstance(payload, (bytes, bytearray, memoryview)):
                raise TypeError('DSP payload must be bytes or a zero-fill length')
            data = bytes(payload)
            length = len(data)
        if (address % 4 or length % 4 or address < last or
                not _accept_address(address, address+length)):
            raise ValueError(f'Invalid, unaligned, or overlapping DSP extension at {address:#x}, length {length}')
        result += header(1 | (0 if data else BLACKFIN_FILL), address, length)
        result += data
        last = address + length
        if address >= DSP_RAM_START:
            first_heap_block = min(first_heap_block, address)
    if len(result) + len(FINAL) > DSP_SPI_END - DSP_SPI_START:
        raise ValueError('DSP extension exceeds its SPI area')
    return bytes(result), _heap_word(first_heap_block)


def _unchanged_load_records(base):
    # Exclude only existing LOAD payload bytes, where callers can apply their
    # same-size DSP instruction patches before linking the extension.
    offset = BASE_STREAM['entries'][1]['header_offset']
    while offset < FINAL_AT:
        flags, _, size, _ = BLACKFIN_HEADER.unpack_from(T4_BIN, offset)
        header_end = offset + BLACKFIN_HEADER.size
        assert base[offset:header_end] == T4_BIN[offset:header_end], hex(offset)
        offset = header_end + (0 if flags & BLACKFIN_FILL else size)
    assert offset == FINAL_AT


def validate(data):
    """Recognize the bounded T5 extended stream or one of the archived inputs."""
    if not __debug__:
        raise RuntimeError('SPI verification requires assertions')
    if data in (T4_BIN, service.OLD, service.T1, service.FACTORY):
        return
    assert len(data) == len(T4_BIN) and data[:4096] == T4_BIN[:4096]
    assert not factory_word_sum(data)
    assert data[ARM_OVERLAY_END:] == T4_BIN[ARM_OVERLAY_END:]
    assert data[FINAL_AT:FINAL_AT + len(SKIP)] == SKIP
    _unchanged_load_records(data)
    stream = blackfin_boot_candidate(data, 0)
    assert stream and stream['entries'] == BASE_STREAM['entries']
    end = stream['end_exclusive']
    assert DSP_SPI_START + len(FINAL) <= end <= DSP_SPI_END
    assert data[end-len(FINAL):end] == FINAL
    assert data[end:DSP_SPI_END] == T4_BIN[end:DSP_SPI_END]
    last = 0
    first_heap_block = DSP_RAM_END
    for flags, address, length, value, _ in layout._records(data, DSP_SPI_START, end-len(FINAL)):
        assert flags in (1, 1 | BLACKFIN_FILL) and value == 0
        assert not (address % 4 or length % 4)
        assert last <= address and _accept_address(address, address + length)
        last = address + length
        if address >= DSP_RAM_START:
            first_heap_block = min(first_heap_block, address)
    assert data[layout.HEAP_OFF:layout.HEAP_OFF + 4] == _heap_word(first_heap_block)


def extend(base_dsp, blocks, *, arm_stage=None, arm_overlay=None):
    """Return an image with new DSP records after the T4 Cortex-M4 SPI sector.

    Inputs can patch existing DSP LOAD payload bytes in place. All boot record
    headers, their offsets, both entries, and the first 4 KiB are preserved
    through the former final record. ARM overlay execution needs a separately
    linked loader and RAM range. ARM SPI and DSP SDRAM are different spaces.
    """
    if not __debug__:
        raise RuntimeError('SPI verification requires assertions')
    assert len(base_dsp) == len(T4_BIN) and base_dsp[:4096] == T4_BIN[:4096]
    assert base_dsp[DSP_SPI_START:] == T4_BIN[DSP_SPI_START:]
    assert base_dsp[layout.HEAP_OFF:layout.HEAP_OFF + 4] == HEAP_T4
    assert blackfin_boot_candidate(base_dsp, 0) == BASE_STREAM
    _unchanged_load_records(base_dsp)
    records, heap_word = _new_records(blocks)
    assert base_dsp[FINAL_AT:DSP_SPI_START] == T4_BIN[FINAL_AT:DSP_SPI_START]
    if arm_stage is not None and len(arm_stage) != ARM_STAGE_SIZE:
        raise ValueError(f'ARM main stage must be exactly {ARM_STAGE_SIZE} bytes')
    if arm_overlay is not None and not 0 < len(arm_overlay) <= ARM_OVERLAY_END - ARM_OVERLAY_START:
        raise ValueError('ARM overlay exceeds its SPI area or is empty')

    out = bytearray(base_dsp)
    out[layout.HEAP_OFF:layout.HEAP_OFF + 4] = heap_word
    out[FINAL_AT:FINAL_AT + len(SKIP)] = SKIP
    end = DSP_SPI_START + len(records) + len(FINAL)
    out[DSP_SPI_START:end] = records + FINAL
    if arm_stage is not None:
        out[ARM_SPI_START:ARM_SPI_START + ARM_STAGE_SIZE] = arm_stage
        arm_sum_at = ARM_SPI_END - 2
        pack_into('<H', out, arm_sum_at, 0)
        stage_sum = factory_word_sum(T4_BIN[ARM_SPI_START:ARM_SPI_END])
        pack_into('<H', out, arm_sum_at, (stage_sum - factory_word_sum(out[ARM_SPI_START:ARM_SPI_END])) & 0xffff)
    if arm_overlay is not None:
        out[ARM_OVERLAY_START:ARM_OVERLAY_START + len(arm_overlay)] = arm_overlay
    pack_into('<H', out, layout.SUM, 0)
    pack_into('<H', out, layout.SUM, -factory_word_sum(out) & 0xffff)
    result = bytes(out)

    validate(result)
    assert blackfin_boot_candidate(result, 0)['end_exclusive'] == end
    assert result[:layout.HEAP_OFF] == base_dsp[:layout.HEAP_OFF]
    assert result[layout.HEAP_OFF + 4:FINAL_AT] == base_dsp[layout.HEAP_OFF + 4:FINAL_AT]
    assert extract_region(result, 2, layout.HEAP, 4) == heap_word
    for address, payload in blocks.items():
        expected = bytes(payload)
        assert extract_region(result, 2, address, len(expected)) == expected
    if arm_stage is None:
        assert result[ARM_SPI_START:ARM_SPI_END] == base_dsp[ARM_SPI_START:ARM_SPI_END]
    else:
        assert result[ARM_SPI_START:ARM_SPI_START + ARM_STAGE_SIZE] == arm_stage
    return result
