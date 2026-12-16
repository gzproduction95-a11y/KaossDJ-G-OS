"""Keep T5's RAM bounds by including the initial Panel struct inside its existing CRC."""
from contextlib import contextmanager
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
from t5.panel import link
from t5.storage import release
import candidate51
from t52 import blink
def compact(source):
    a=source.index('static void initialize(void)')
    b=source.index('/* Emit original UART',a)
    source=source[:a]+'''_Static_assert(__builtin_offsetof(struct Panel, programs)==10, "program layout");
_Static_assert(__builtin_offsetof(struct Panel, wheel[0].pitch)==30, "pitch layout");
_Static_assert(__builtin_offsetof(struct Panel, wheel[1].pitch)==34, "pitch layout");
_Static_assert(__builtin_offsetof(struct Panel, x)==8, "xy layout");
''' +source[b:]
    source=source.replace('initialize();','')
    # The duplicate empty-slot check is already performed in start_target;
    # the only native MIDI exit for these six keys is still suppressed.
    q=source.index('        if (!panel->programs[8 + offset]')
    z=source.index('        target(side, FIRST_KEY + offset',q)
    assert 'if (!program || PROGRAM >= INPUT_FX || duplicate(program))' in source
    return source[:q]+source[z:]
@contextmanager
def seeded():
    build=release.boot_image
    def boot(vsb,t4_event):
        v,raw=build(vsb,t4_event)
        assert len(raw)==link.READY-link.CODE and not any(raw[-48:])
        state=bytearray(48)
        state[7:10]=bytes([1,64,64])
        state[10:18]=bytes([52,34,14,1,75,42,63,48])
        state[30]=state[34]=64
        return v,raw[:-48]+state
    with patch.object(release,'boot_image',boot):
        yield
if __name__=='__main__':
    with TemporaryDirectory() as tmp:
        p=Path(tmp)
        (p/'panel.c').write_text(compact(blink.panel_source(candidate51.panel_source())))
        with patch.object(link,'HERE',p):
            print(len(link.compile_panel(0x20004a51,link.STATE)[0]),'of',link.STATE-link.CODE)
