"""Link a named DSP probe using the unused tail of the archived boot stream."""
from struct import pack
from pathlib import Path

from check_dsp_trace_layout import header, loaded_ranges
from check_dsp_trace_observer import direct_call
from check_dsp_background_layout import HEAP_LENGTH
from extract_dsp_region import extract_region
from inspect_spi_dump import BLACKFIN_FILL, BLACKFIN_FINAL, BLACKFIN_HEADER, factory_word_sum

CODE, STATE, STATE_BYTES = 0xe7f100, 0xe7f300, 368
END_RECORD, CHECKSUM = 0x7fe04, 0x7fffe
MIX_CALL, MIX_NATIVE = 0xe9eb6e, 0xe9e63e
POLL_WORD, POLL_TARGET = 0xe7fd58, CODE+2


def stream_offset(image, address, length):
    stream,_=loaded_ranges(image)
    offset=stream['entries'][1]['header_offset']
    while offset<stream['end_exclusive']:
        flags,target,n,_=BLACKFIN_HEADER.unpack_from(image,offset)
        data=offset+16
        if target<=address and address+length<=target+n:
            assert not flags&0x9100
            return data+address-target
        offset=data+(0 if flags&BLACKFIN_FILL else n)
    raise ValueError(f'{address:#x} is absent from the DSP boot stream')


def add_probe(prior, asm):
    original,old_ranges=loaded_ranges(prior)
    assert original['end_exclusive']==END_RECORD+16 and factory_word_sum(prior)==0
    assert prior[END_RECORD+16:CHECKSUM]==b'\xff'*(CHECKSUM-END_RECORD-16)
    assert BLACKFIN_HEADER.unpack_from(prior,END_RECORD)[0]&BLACKFIN_FINAL
    probe=asm(Path(__file__).with_name('dsp_r9_trace.S').read_text())
    assert CODE+len(probe)<=STATE and STATE+STATE_BYTES<=0xe7f600
    records=(header(1,CODE,len(probe))+probe+header(1|BLACKFIN_FILL,STATE,STATE_BYTES,0)
             +prior[END_RECORD:END_RECORD+16])
    assert END_RECORD+len(records)<CHECKSUM

    image=bytearray(prior)
    edits={
        MIX_CALL:(direct_call(MIX_CALL,MIX_NATIVE),direct_call(MIX_CALL,CODE)),
        POLL_WORD:(bytes.fromhex('40 a1'),pack('<H',0x2000|(((POLL_TARGET-POLL_WORD)//2)&0xfff))),
        HEAP_LENGTH:(pack('<I',0x7f5ff),pack('<I',CODE-0xe00000-1)),
    }
    for address,(expected,replacement) in edits.items():
        offset=stream_offset(prior,address,len(expected))
        assert prior[offset:offset+len(expected)]==expected
        image[offset:offset+len(expected)]=replacement
    image[END_RECORD:END_RECORD+len(records)]=records
    image[CHECKSUM:CHECKSUM+2]=bytes(2)
    image[CHECKSUM:CHECKSUM+2]=pack('<H',(-factory_word_sum(image))&65535)
    result=bytes(image)
    stream,ranges=loaded_ranges(result)
    assert stream['entries']==original['entries']
    assert stream['end_exclusive']==END_RECORD+len(records)
    assert ranges==sorted(old_ranges+[(CODE,CODE+len(probe)),(STATE,STATE+STATE_BYTES)])
    assert result[:4096]==prior[:4096] and factory_word_sum(result)==0
    assert extract_region(result,2,CODE,len(probe))==probe
    assert extract_region(result,2,STATE,STATE_BYTES)==bytes(STATE_BYTES)
    changed={a for a in range(0,len(prior),4096) if prior[a:a+4096]!=result[a:a+4096]}
    assert changed=={0x1f000,0x55000,0x70000,0x7f000},changed
    print('DSP probe',len(probe),'bytes, heap reservation',hex(CODE),
          'boot trailer',hex(stream['end_exclusive']))
    return result,{CODE:len(probe),STATE:STATE_BYTES}
