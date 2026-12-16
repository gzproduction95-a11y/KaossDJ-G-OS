"""Build an in-memory T5 pair and a maintenance-compatible T4 rollback."""

from dataclasses import dataclass
from hashlib import sha256

from dsp_r9_layout import stream_offset
from extract_dsp_region import extract_region
from integrated import build6

from t5.panel.link import boot_image

from . import arm, pair, spi


@dataclass(frozen=True)
class Candidate:
    vsb: bytes
    dsp: bytes
    stage: bytes
    ipl: bytes
    entries: dict
    rollback_vsb: bytes

    @property
    def runtime_pair(self):
        return self.vsb, self.dsp, self.stage, self.ipl, self.entries

    @property
    def hashes(self):
        return tuple(sha256(blob).hexdigest() for blob in (self.vsb, self.dsp, self.rollback_vsb))


def build(blocks, patches):
    """Apply existing DSP edits, add new records, and link the T5 panel loader.

    DSP patches identify already loaded addresses, not SPI offsets. Blocks
    identify new addresses in a reserved DSP range. A positive integer in
    blocks means a zero-fill size. This function does not publish or sign.
    """
    vsb, dsp, stage, ipl, entries = build6()
    assert vsb == spi.T4_VSB and dsp == spi.T4_BIN
    work = bytearray(dsp)
    last = 0
    for address, payload in sorted(patches.items()):
        if not isinstance(payload, (bytes, bytearray, memoryview)):
            raise TypeError('DSP patch payload must be bytes')
        data = bytes(payload)
        if address < last or not data:
            raise ValueError(f'Stale, empty, or overlapping T4 DSP patch at {address:#x}')
        offset = stream_offset(dsp, address, len(data))
        heap = spi.layout.HEAP_OFF
        if offset < heap + 4 and heap < offset + len(data):
            raise ValueError('Use a DSP block to request a heap reservation')
        work[offset:offset + len(data)] = data
        last = address + len(data)

    vsb, panel = boot_image(vsb, entries['panel_event'])
    vsb, overlay = arm.link(vsb, stage, panel)
    out = spi.extend(work, blocks, arm_overlay=overlay)
    for address, data in patches.items():
        assert extract_region(out, 2, address, len(data)) == bytes(data)
    full_vsb = pair.patch_pair(vsb, out)
    rollback = pair.rollback_vsb(out)
    pair.verify(full_vsb, out)
    pair.verify(rollback, spi.T4_BIN, out)
    return Candidate(full_vsb, out, stage, ipl, entries, rollback)
