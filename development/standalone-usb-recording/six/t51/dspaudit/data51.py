"""Optional evaluation only, always nest inside dspaudit.layout51.active().
Leave the DMA destinations in L1. Put descriptor sources and CPU-only shadow
state in the existing write-through DSP heap-3 extension page."""
from contextlib import contextmanager,ExitStack
from unittest.mock import patch
from struct import pack
import sys

DATA=0xe74000
OLD=0xcc0000
SIZE=0x4000
LENGTH=0xe8242c
@contextmanager
def cached():
    import shadow,loader,verify,matrix,independent
    from t5.engine import isr
    from t5.storage import spi
    assert shadow.WORK==0xff906c00
    assert LENGTH==spi.layout.HEAP
    assert DATA+SIZE==spi.DSP_RAM_END
    assert shadow.DATA==loader.DATA==isr.SHADOW_DATA==OLD
    build0=loader.build
    code0=shadow.code
    def code():
        pieces=code0()
        k=shadow.new(0xe80000)
        at=LENGTH-0xe80000
        expected=pack('<I',DATA-spi.FACTORY_HEAP_BASE-1)
        present=pieces[k][at:at+4]
        assert present in (shadow.extract_region(shadow.raw,2,LENGTH,4),expected),present.hex()
        if present!=expected:
            pieces[k]=pieces[k][:at]+expected+pieces[k][at+4:]
        return pieces
    def build():
        b=build0()
        assert DATA not in b.blocks
        b.blocks[DATA]=SIZE
        return b
    def reg(alt,off):
        if alt:return DATA+off if off<0x4000 else shadow.WORK+off-0x4000
        return base_reg(alt,off)
    base_reg=matrix.reg
    for f in (verify.target,verify.fixture,independent.player):f.cache_clear()
    try:
        with ExitStack() as stack:
            for mod in (shadow,loader,verify,independent,matrix,sys.modules.get('compare')):
                if getattr(mod,'DATA',None)==OLD:
                    stack.enter_context(patch.object(mod,'DATA',DATA))
            for mod in (shadow,loader,verify):
                stack.enter_context(patch.object(mod,'code',code))
            for mod,name,new in ((matrix,'reg',reg),(isr,'SHADOW_DATA',DATA),
                                  (loader,'build',build),(verify,'build',build)):
                stack.enter_context(patch.object(mod,name,new))
            yield build
    finally:
        for f in (verify.target,verify.fixture,independent.player):f.cache_clear()
