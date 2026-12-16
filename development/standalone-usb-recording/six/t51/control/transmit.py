"""Replace the existing MIDI producer in place, matched only to T5."""
from pathlib import Path
from struct import pack_into,unpack_from
from inspect_spi_dump import factory_word_sum
from check_recording import assemble
STOCK=bytes.fromhex('70b50546684800780c46a0b109e015f8011b3046fff7cbff08e0fff7dffefff707fffff7dbff8442f7dc5d4e2046411e00288cb2ebd170bd')
def patch(vsb):
    code=assemble(Path(__file__).with_name('tx.S'))
    i=0xb50c-0x4f00
    assert len(STOCK)==len(code)==56 and vsb[i:i+56]==STOCK
    assert unpack_from('<I',vsb,0xb6b4-0x4f00)[0]==0x20004338
    assert unpack_from('<I',vsb,0xb6ac-0x4f00)[0]==0x20002b00
    out=bytearray(vsb)
    out[i:i+56]=code
    pack_into('<H',out,270,0)
    pack_into('<H',out,270,-factory_word_sum(out[256:])&65535)
    assert not factory_word_sum(out[256:])
    return bytes(out)
