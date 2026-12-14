"""Reclaim exact app duplicates of the archived, immutable IPL."""
from hashlib import sha256
from struct import pack, unpack_from

from compact_panel_masks import compact_panel_masks
from firmware_layout import APP_ADDRESS, thumb_branch

IPL_SHA = "cb4dc5bc17fd99c09ddd06ebe5d190160cee07ad9fdb3e306a804c7bd2ed6b00"
# Exact immutable implementations: memcpy, USB endpoint settings and memset,
# endpoint status and scatter-load RLE, NVIC reset and USB endpoint flags.
MIRRORS = (
    (0xd8a8,0xd944,0x3984,(0xd8a8,)),
    (0xdad8,0xdbcc,0x3bdc,(0xdad8,0xdb52,0xdb5a)),
    (0xdc9c,0xdd58,0x3e10,(0xdc9c,0xdcfa)),
    (0xddb0,0xde4e,0x3ecc,(0xddb0,0xde00)),
    # USB interrupt flags, with its own PC-relative constant included.
    (0xe0c0,0xe0f8,0x413c,(0xe0c0,)),
    (0xe244,0xe26c,0x426c,(0xe244,)),
    (0xe324,0xe364,0x430c,(0xe324,0xe33c,0xe350)),
)
FACTORY_DESCRIPTOR = 0xf6b0
IPL_DESCRIPTOR = 0x43d8
MIRROR_DATA_END = 0xf8d8


def reclaim(application, stock, ipl):
    assert len(ipl) == APP_ADDRESS and sha256(ipl).hexdigest() == IPL_SHA
    packed, (start, panel_end) = compact_panel_masks(application,stock)
    assert panel_end == FACTORY_DESCRIPTOR
    body = bytearray(packed)

    def original(start, end):
        return stock[start-APP_ADDRESS:end-APP_ADDRESS]

    shared = original(FACTORY_DESCRIPTOR,MIRROR_DATA_END)
    assert body[FACTORY_DESCRIPTOR-APP_ADDRESS:MIRROR_DATA_END-APP_ADDRESS] == shared
    split = 0xf83c-FACTORY_DESCRIPTOR
    assert ipl[IPL_DESCRIPTOR:IPL_DESCRIPTOR+split] == shared[:split]
    assert ipl[0x4678:0x4678+len(shared)-split] == shared[split:]
    for at, source, alias in ((0xf940,FACTORY_DESCRIPTOR,IPL_DESCRIPTOR),(0xe28c,0xf83c,0x4678)):
        assert unpack_from("<I",body,at-APP_ADDRESS)[0] == source
        body[at-APP_ADDRESS:at-APP_ADDRESS+4] = pack("<I",alias)

    free = [(start,MIRROR_DATA_END)]
    for lo,hi,alias,entries in MIRRORS:
        assert entries[0] == lo
        assert body[lo-APP_ADDRESS:hi-APP_ADDRESS] == original(lo,hi) == ipl[alias:alias+hi-lo]
        for entry,next_entry in zip(entries,(*entries[1:],hi)):
            instruction = thumb_branch(entry,alias+entry-lo)
            body[entry-APP_ADDRESS:entry-APP_ADDRESS+4] = instruction
            begin, end = (entry+7)&~3,next_entry&~3
            if end > begin:
                free.append((begin,end))
    return body, tuple(free)
