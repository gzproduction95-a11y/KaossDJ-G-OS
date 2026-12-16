"""Add pre-issue barriers to T5's copied graph, leaving native code untouched."""
from contextlib import contextmanager
from struct import pack
from unittest.mock import patch

from side import direct_jump
from t5.engine import fast_graph

COPY = 0xCD8000
DMA_WRITE = 0xFFA0340E
DMA_READ = 0xFFA034AE
BEFORE_WRITE_POLL = 0xFFA033FE
READ_DECISION = 0xFFA03498


def ordered_payload(payload, assemble, address=COPY):
    source = fast_graph.ORIGIN
    assert address % 4 == len(payload) % 4 == 0
    sync = assemble('.text\nSSYNC;\n')[:2]
    assert sync == bytes.fromhex('2400')
    ordered = bytearray(payload)
    # The read-side conditional branch originally targets the first instruction
    # after its saved sequence. In the helper it targets the barrier instead.
    for site, resume, signature in ((BEFORE_WRITE_POLL, BEFORE_WRITE_POLL + 2, '6c90'),
                                    (READ_DECISION, DMA_READ, '0b14')):
        offset = site - source
        end = resume - source
        saved = payload[offset:end]
        assert saved.startswith(bytes.fromhex(signature)), saved.hex()
        helper = address + len(ordered)
        delta = (helper - address - offset) // 2
        assert 0 <= delta < 0x800
        ordered[offset:offset + 2] = pack('<H', 0x2000 | delta)
        back = direct_jump(helper + len(saved) + len(sync), address + end)
        ordered.extend(saved + sync + back)
    assert address + len(ordered) <= 0xCDC000
    return bytes(ordered)


@contextmanager
def ordered_dma():
    base = fast_graph.production

    def production(raw, assemble, address=COPY):
        spec = base(raw, assemble, address)
        spec['blocks'][address] = ordered_payload(spec['blocks'][address], assemble, address)
        return spec

    with patch.object(fast_graph, 'production', production):
        yield


if __name__ == '__main__':
    from candidate51 import isolated
    from pathlib import Path
    import sys
    import joint
    import verify

    ids = [int(arg) for arg in sys.argv[1:]] or [1, 22, 52, 75, 79]
    original = fast_graph.production(verify.raw, verify.asm)['blocks'][COPY]
    with isolated(), ordered_dma():
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 't51' / 'dspaudit'))
        from data51 import cached

        with cached():
            built, linked = verify.target()
            payload = built.blocks[COPY]
            assert verify.extract_region(linked.dsp, 2, COPY, len(payload)) == payload
            for start, width in ((DMA_WRITE, 20), (DMA_READ, 32)):
                offset = start - fast_graph.ORIGIN
                assert payload[offset:offset + width] == original[offset:offset + width]
            print('DMA issue windows preserved', 'appended bytes', len(payload) - len(original), flush=True)
            verify.check_copy()
            for program in ids:
                result = verify.compare(program)
                print(*result, flush=True)
                assert result[1] == 'MATCH', result
            joint.joint(52, 75, 3, 512)
            joint.joint(75, 52, 3, 512)
