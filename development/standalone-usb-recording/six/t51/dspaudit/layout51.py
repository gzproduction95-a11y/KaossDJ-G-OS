"""Scoped T5 WORK relocation. Build in memory, never write a device/image.

Use within the existing T5 build environment, in one generator process.
    from dspaudit.layout51 import active
    with active() as build:
        linked = build()
        candidate = release.build(linked.blocks, linked.patches)
Avoid retaining imported module-level function aliases outside the scope.
"""
from contextlib import contextmanager, ExitStack
from struct import pack
from unittest.mock import patch
import sys

HEAP_LENGTH = 0xe82414
HEAP_BASE = 0xff904600
LIMIT = 0xff908000
WORK = LIMIT - 0x1400
OLD_WORK = 0xcc4000
CONTROLS = 0xcc8700
ORIGINAL = pack('<I', LIMIT - HEAP_BASE - 1)
SHORTER = pack('<I', WORK - HEAP_BASE - 1)

def _clear_caches():
    for name,attrs in (('shadow',('code',)),('verify',('target','fixture')),
                       ('independent',('player',)),('compare',('frame_runner',))):
        mod=sys.modules.get(name)
        if mod:
            for attr in attrs:
                fn=getattr(mod,attr,None)
                if hasattr(fn,'cache_clear'):fn.cache_clear()

@contextmanager
def active():
    import loader,shadow,verify,independent,matrix
    from t5.engine import isr
    assert shadow.WORK == loader.WORK == isr.SHADOW_WORK == OLD_WORK
    factory_new=shadow.new
    init=loader.init_source
    make=loader.build
    base_code=shadow.code
    load=isr.load

    def relocate(a):
        if 0xe9b28c <= a < 0xe9b294:
            return CONTROLS + (a - 0xe9b28c)
        return factory_new(a)

    def code():
        # The shadow's E80000..E82fff read-only copy includes E82414.
        # Verify its new linked value, not the stock length in the recipe.
        pieces=base_code()
        a=relocate(0xe80000)
        off=HEAP_LENGTH-0xe80000
        old=pieces[a][off:off+4]
        assert old in (ORIGINAL,SHORTER)
        if old==ORIGINAL:
            pieces[a]=pieces[a][:off]+SHORTER+pieces[a][off+4:]
        return pieces

    def source(prune, table):
        # Preserve the existing cold global and scratch reset. WORK has its
        # own disjoint clear in L1. Each parameter reset precedes seeding.
        code=init(prune,table)
        initial=load('P1',0x8800//4)
        assert code.count(initial)==1
        code=code.replace(initial,load('P1',0x4000//4))
        end='zctx: [P0++]=R0;'
        add=f"""
{load('P0',shadow.GLOBAL)}
{load('P1',0x800//4)}
R0=0;
LSETUP(zglobal,zglobal) LC0=P1;
zglobal: [P0++]=R0;
{load('P0',WORK)}
{load('P1',(LIMIT-WORK)//4)}
R0=0;
LSETUP(zfast,zfast) LC0=P1;
zfast: [P0++]=R0;
"""
        assert code.count(end)==1
        code=code.replace(end,end+add)
        old=load('R1',OLD_WORK+0xd90)
        new=load('R1',WORK+0xd90)
        assert code.count(old)+code.count(new)==1
        return code.replace(old,new)

    def build():
        linked=make()
        # Table in a real DSP LOAD record. Keep the raw image and patch map
        # consistent, as the two T5 fixtures consume different views.
        assert HEAP_LENGTH not in linked.patches
        loader.replace(linked.work,HEAP_LENGTH,ORIGINAL,SHORTER)
        linked.patches[HEAP_LENGTH]=SHORTER
        assert loader.extract_region(linked.work,2,HEAP_LENGTH,4)==SHORTER
        return linked

    old_reg=matrix.reg
    def reg(alt,off):
        if alt and 0x4000<=off<0x5400:
            return WORK+off-0x4000
        return old_reg(alt,off)

    _clear_caches()
    try:
        with ExitStack() as stk:
            for mod in [shadow,loader,verify,independent,sys.modules.get('compare')]:
                if getattr(mod,'WORK',None)==OLD_WORK:
                    stk.enter_context(patch.object(mod,'WORK',WORK))
            for mod in [shadow,loader,verify]:
                stk.enter_context(patch.object(mod,'code',code))
            for mod,name,val in ((matrix,'reg',reg),(isr,'SHADOW_WORK',WORK),(shadow,'new',relocate),
                                 (loader,'new',relocate),(loader,'init_source',source),
                                 (loader,'build',build),(verify,'build',build)):
                stk.enter_context(patch.object(mod,name,val))
            yield build
    finally:
        _clear_caches()
