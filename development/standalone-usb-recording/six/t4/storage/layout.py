"""Repack only ordinary Blackfin LOAD / FILL / LOAD runs in the second boot stream.

No code executes on the host from the image. The Blackfin loader sees its own
record types, and every header keeps a valid XOR checksum. Existing extension
records retain both their physical offsets and destinations.
"""
from collections import deque
from functools import reduce
from operator import xor
from pathlib import Path
from struct import pack, pack_into, unpack_from

from inspect_spi_dump import (BLACKFIN_HEADER as H, BLACKFIN_FILL as FILL,
                              BLACKFIN_IGNORE as IGNORE, blackfin_boot_candidate, factory_word_sum)
from extract_dsp_region import extract_region
from hashlib import sha256

ROOT = Path(__file__).resolve().parents[4]
BASE = ROOT/'固件交付/DualDeck-T3.3'
OLD = next(BASE.glob('*.bin')).read_bytes()
assert sha256(OLD).hexdigest()=='8cd0cfe9de07b1262823da3c4e2480e7570882d6669bff8b020564626548a00b'
OLD_STREAM = blackfin_boot_candidate(OLD,0)
LOW, HIGH = 0xe78000,0xe7f100
HEAP, HEAP_OFF = 0xe8242c,0x559e4
SUM = 0x7fffe
WINDOWS = ((0x105f4,0x12e58,736), (0x13ff8,0x1ae18,2592),
           (0x1afcc,0x1ce08,428), (0x1cfe8,0x1fdb4,920),
           (0x1ffb0,0x2b2cc,4308))
CAPACITY = sum(n-16 for _,_,n in WINDOWS)


def _header(flags, address, length):
    b = H.pack(0xad000000 | flags,address,length,0)
    return b[:2]+bytes([reduce(xor,b)])+b[3:]


def _records(data,lo,hi):
    while lo < hi:
        flags, dest, size, value = H.unpack_from(data,lo)
        assert reduce(xor,data[lo:lo+16]) == 0
        flags &= 0xffff
        stop = lo+16+(0 if flags&FILL else size)
        yield flags,dest,size,value,data[lo:stop]
        lo = stop
    assert lo == hi


def _compact(image, lo, hi, credit, maxcredit):
    """Use a subset of the short fills so no spare loader records are needed."""
    rows = list(_records(image,lo,hi))
    weights = {}
    prev = rows[0][1]
    for i,(f,a,n,z,_) in enumerate(rows):
        assert f in (1,1|FILL) and not (a%4 or n%4) and a == prev
        assert 0xae0b5e <= a < a+n <= 0xafeb60 and (f != 1 or z == 0)
        prev = a+n
        if 0 < i < len(rows)-1 and f == 1|FILL and n < 32 and rows[i-1][0] == rows[i+1][0] == 1:
            weights[i] = 32-n
    assert sum(weights.values()) == maxcredit and 0 < credit <= maxcredit
    # Every window has enough 4-byte savings to choose an exact multiple.
    merge = set()
    due = credit
    for i,w in sorted(weights.items(),key=lambda item:-item[1]):
        if w <= due:
            merge.add(i)
            due -= w
    assert due == 0
    out = bytearray()
    i = 0
    while i < len(rows):
        f,a,n,z,b = rows[i]
        if i+1 in merge:
            payload = bytearray(b[16:])
            while i+1 in merge:
                _,_,length,value,_ = rows[i+1]
                payload.extend(pack('<I',value)*(length//4))
                payload.extend(rows[i+2][-1][16:])
                i += 2
            assert len(payload) <= 4096
            out += _header(1,a,len(payload))+payload
        else:
            out += b
        i += 1
    assert len(out) == hi-lo-credit
    return out


def _blocks(blocks):
    # Inputs are code or data bytes. An integer requests a zero-fill record.
    out = deque()
    last = LOW
    for a,block in sorted(blocks.items()):
        if type(block) is int:
            n = block
        else:
            assert isinstance(block,(bytes,bytearray,memoryview))
            block = bytes(block)
            n = len(block)
            if not any(block):
                block = n
        if n <= 0 or a%4 or n%4 or not last <= a < a+n <= HIGH:
            raise ValueError(f'Invalid, unaligned, or overlapping extension at {a:#x}, length {n}')
        if out and a == last and type(out[-1][1]) == type(block):
            start,prev = out.pop()
            out.append((start,prev+block))
        else:
            out.append((a,block))
        last = a+n
    if not out:
        raise ValueError('No Blackfin components supplied')
    return out


def _original_and_additions(img):
    """Decode the ordered writes, comparing the whole image, not only a sample."""
    stream = blackfin_boot_candidate(img,0)
    assert stream and stream['entries']==OLD_STREAM['entries']
    assert stream['end_exclusive']==OLD_STREAM['end_exclusive']
    old = []
    new = {}
    for f,a,n,v,raw in _records(img,stream['entries'][1]['header_offset'],stream['end_exclusive']):
        if f&IGNORE or not n:
            old.append((None,raw))
            continue
        block = (pack('<I',v)*((n+3)//4))[:n] if f&FILL else raw[16:]
        if LOW < a+n and a < HIGH:
            assert LOW <= a < a+n <= HIGH and f in (1,1|FILL)
            for j in range(a,a+n):
                assert j not in new
                new[j] = block[j-a]
        else:
            if f & ~FILL != 1:
                old.append((None,raw))
            elif old and old[-1][0] is not None and old[-1][0]+len(old[-1][1]) == a:
                old[-1][1].extend(block)
            else:
                old.append((a,bytearray(block)))
    return old,new


def link(image,blocks):
    """Insert extension bytes and workspace records, reserve heap, update checksum.

    Input is the T3.3 image with the caller's same-size patches already applied.
    Addresses and lengths must both be multiples of four. A caller may use an int
    in place of a byte string to request that many zero-initialized bytes.
    """
    if not __debug__:
        raise RuntimeError('The loader verifier requires Python assertions')
    assert len(image)==len(OLD) and image[:0x1000]==OLD[:0x1000]
    assert blackfin_boot_candidate(image,0)==OLD_STREAM
    assert image[HEAP_OFF:HEAP_OFF+4]==pack('<I',HIGH-0xe00000-1)
    assert extract_region(image,2,HEAP,4)==image[HEAP_OFF:HEAP_OFF+4]
    want = _blocks(blocks)
    raw = bytearray(image)
    pack_into('<I',raw,HEAP_OFF,LOW-0xe00000-1)
    before,conflicts = _original_and_additions(raw)
    assert not conflicts
    expected = {}
    for a,block in want:
        expected.update(enumerate(bytes(block),a))
    for lo,hi,cap in sorted(WINDOWS,key=lambda row:-row[2]):
        if not want:
            break
        extra = bytearray()
        while want and cap-len(extra)>=16:
            a,block = want[0]
            if type(block) is int:
                extra += _header(1|FILL,a,block)
                want.popleft()
            else:
                n = min(len(block),cap-len(extra)-16)
                if n == 0:
                    break
                extra += _header(1,a,n)+block[:n]
                want.popleft()
                if n < len(block):
                    want.appendleft((a+n,block[n:]))
        packed = _compact(raw,lo,hi,len(extra),cap)
        assert len(packed)+len(extra)==hi-lo
        raw[lo:hi]=packed+extra
    if want:
        deficit = sum(16 + (0 if type(b) is int else len(b)) for _,b in want)
        raise ValueError(f'Insufficient Blackfin LDR space, need {deficit} bytes including headers')
    pack_into('<H',raw,SUM,0)
    pack_into('<H',raw,SUM,(-factory_word_sum(raw)) & 65535)
    result = bytes(raw)
    after,actual = _original_and_additions(result)
    assert after==before and actual==expected
    assert len(result)==len(image) and result[:0x105f4]==image[:0x105f4]
    assert result[0x2b2cc:HEAP_OFF]==image[0x2b2cc:HEAP_OFF]
    assert result[HEAP_OFF+4:SUM]==image[HEAP_OFF+4:SUM] and result[SUM+2:]==image[SUM+2:]
    assert not factory_word_sum(result)
    return result
