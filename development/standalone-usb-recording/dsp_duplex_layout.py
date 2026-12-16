"""Link the Deck A PCM selector alongside the R9 diagnostic DSP code."""

from pathlib import Path
from struct import pack

from check_dsp_trace_layout import header, loaded_ranges
from dsp_r9_layout import CHECKSUM, CODE, END_RECORD, STATE, STATE_BYTES, stream_offset
from extract_dsp_region import extract_region
from inspect_spi_dump import BLACKFIN_FILL, BLACKFIN_HEADER, factory_word_sum

HERE = Path(__file__).resolve().parent
ROUTE = 0xe9e8e0
NATIVE_GAIN = 0xe9e8e6
NATIVE_DRY = 0xe9e910
EXPECTED_ROUTE = bytes.fromhex('084971901610')
PHASE_BASE, PHASE_STATE, TREMOLO_HOOK = 0xe7f480, 0xe7f470, 0xffa04254
UART_CC_CALL, STOCK_SESSION = 0xe9df56, 0xe7fc00
PHASE_RECORD, PHASE_RECORD_END = 0x7408c, 0x74170


def direct_jump(source, target):
    displacement = (target - source) // 2
    assert source + 2 * displacement == target and -(1 << 23) <= displacement < 1 << 23
    return pack('<2H', 0xe200 | ((displacement >> 16) & 255), displacement & 65535)


def call(source, target):
    branch = direct_jump(source, target)
    return pack('<H', 0xe300 | branch[0]) + branch[2:]


def add_duplex_selector(r9, assemble):
    stream, ranges = loaded_ranges(r9)
    original_trace = extract_region(r9, 2, CODE, 0x174)
    trace_path = HERE / 'dsp_r9_trace.S'
    trace_source = trace_path.read_text()
    assert assemble(trace_source) == original_trace
    # The R9 mixer target is known at link time. Short immediates of this
    # trace are positive and have the same value after sign extension.
    stock_call = '    P1.L = 0xe63e;\n    P1.H = 0xe9;\n    CALL (P1);'
    assert trace_source.count(stock_call) == 1
    trace_source = trace_source.replace(stock_call, '.short 0xdead, 3')
    trace_source = trace_source.replace('R0 = 16 (Z);', 'R0 = 16 (X);')
    trace_source = trace_source.replace('R1 = 10 (Z);', 'R1 = 10 (X);')
    trace = bytearray(assemble(trace_source))
    position = trace.index(pack('<2H', 0xdead, 3))
    trace[position:position+4] = call(CODE + position, 0xe9e63e)

    selector_address = CODE + len(trace)
    selector = bytearray(assemble((HERE / 'dsp_duplex_input.S').read_text()))
    for tag, address in ((1, NATIVE_GAIN), (2, NATIVE_DRY)):
        offset = selector.index(pack('<2H', 0xdead, tag))
        selector[offset:offset+4] = direct_jump(selector_address + offset, address)
    payload = trace + selector
    assert CODE + len(payload) <= STATE
    end = stream['end_exclusive']
    final = r9[end-16:end]
    assert BLACKFIN_HEADER.unpack_from(r9, END_RECORD)[1:3] == (CODE, len(original_trace))
    trailer = (header(1, CODE, len(payload)) + payload
               + header(1 | BLACKFIN_FILL, STATE, STATE_BYTES + 4) + final)
    assert END_RECORD + len(trailer) <= CHECKSUM
    image = bytearray(r9)
    image[END_RECORD:CHECKSUM] = trailer.ljust(CHECKSUM-END_RECORD, b'\xff')
    route_offset = stream_offset(r9, ROUTE, len(EXPECTED_ROUTE))
    assert r9[route_offset:route_offset+6] == EXPECTED_ROUTE
    image[route_offset:route_offset+6] = direct_jump(ROUTE, selector_address) + bytes(2)

    phase = assemble((HERE / 'dsp_duplex_phase.S').read_text())
    flags, target, length, _ = BLACKFIN_HEADER.unpack_from(r9, PHASE_RECORD)
    assert (flags & 65535, target, length) == (1, 0xff901540, 212)
    previous = r9[PHASE_RECORD+16:PHASE_RECORD+16+length]
    assert previous[:208] == b'\xff'*208 and len(phase) <= 176
    assert PHASE_RECORD+16+length == PHASE_RECORD_END
    image[PHASE_RECORD:PHASE_RECORD_END] = (
        header(1 | BLACKFIN_FILL, target, 208, 0xffffffff)
        + header(1, target+208, 4) + previous[208:]
        + header(1, PHASE_BASE, 176) + phase.ljust(176, b'\0')
    )
    uart_offset = stream_offset(r9, UART_CC_CALL, 4)
    assert r9[uart_offset:uart_offset+4] == call(UART_CC_CALL, STOCK_SESSION)
    image[uart_offset:uart_offset+4] = call(UART_CC_CALL, PHASE_BASE)
    routine = stream_offset(r9, TREMOLO_HOOK, 10)
    assert r9[routine:routine+10] == bytes.fromhex('00e80700eb052832a66f')
    image[routine:routine+10] = pack('<5H', 0xe109, (PHASE_BASE+0x40)&65535,
                                     0xe149, PHASE_BASE>>16, 0x0051)
    image[CHECKSUM:CHECKSUM+2] = bytes(2)
    image[CHECKSUM:CHECKSUM+2] = pack('<H', (-factory_word_sum(image)) & 65535)
    routed = bytes(image)
    new_stream, new_ranges = loaded_ranges(routed)
    assert new_stream['entries'] == stream['entries']
    old = (CODE, CODE + len(original_trace))
    assert new_ranges == sorted([v for v in ranges if v not in (old, (STATE, STATE+STATE_BYTES))]
                                + [(CODE, CODE+len(payload)), (STATE, STATE+STATE_BYTES+4),
                                   (PHASE_BASE, PHASE_BASE+176)])
    assert extract_region(routed, 2, selector_address, len(selector)) == selector
    assert factory_word_sum(routed) == 0
    changed = {a for a in range(0, len(r9), 4096) if r9[a:a+4096] != routed[a:a+4096]}
    assert changed == {0x6f000, 0x70000, 0x74000, 0x78000, 0x7f000}, changed
    return routed, selector_address, {CODE: len(payload), STATE: STATE_BYTES+4, PHASE_BASE: 176}
