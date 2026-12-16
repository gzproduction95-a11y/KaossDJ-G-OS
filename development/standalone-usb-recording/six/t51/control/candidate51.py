"""Build a T5.1 experiment in memory. Never overwrite or install T5."""
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from t5.panel import link
from t5.storage import pair,release
from tempo import patch as tempo_patch
from transmit import patch as tx_patch
import shadow,loader,verify
from dspaudit.layout51 import active
HERE=Path(__file__).resolve().parent
T5=HERE.parents[3]/'固件交付'/'DualDeck-T5'
def panel_source():
    source=(link.HERE/'panel.c').read_text()
    old='        target(side, FIRST_KEY + offset, 8 + offset, value != 0);'
    assert source.count(old)==1
    # Empty keys are inert even before the assignment helper. Shift remains
    # visible via the native held-mask update prior to the event hook.
    # In Standalone the side wheels have local jobs. Do not also enqueue
    # the stock USB MIDI jog messages from 0x55a2. Keep both Pitch controls.
    boundary='    } else if (key == 0x28 || key == 0x57 || key == 0x22 || key == 0x51) {'
    pitch='        adjust_wheel(key == 0x57 || key == 0x51, key, value);'
    assert source.count(boundary)==source.count(pitch)==1
    source=source.replace(boundary,'        return;\n'+boundary)
    source=source.replace(pitch,pitch+'\n        if (key == 0x28 || key == 0x57) return;')
    return source.replace(old,'''        if (!panel->programs[8 + offset] &&
            !(U32(0x20001ba4) & BIT(side ? 26 : 1)))
            return;
        target(side, FIRST_KEY + offset, 8 + offset, value != 0);
        return;''')

@contextmanager
def isolated():
    # T5 imports/caches the builder in multiple modules. Run in a fresh
    # process and force the code and assembly tables to be reconstructed.
    with TemporaryDirectory() as tmp:
        path=Path(tmp)
        (path/'panel.c').write_text(panel_source())
        (path/'guard.S').write_bytes((link.HERE/'guard.S').read_bytes())
        with patch.object(link,'HERE',path),active():
            yield

def candidate():
    b,c=verify.target()
    v=tx_patch(tempo_patch(c.vsb))
    old=next(T5.glob('*.bin')).read_bytes()
    assert pair.sectors(c.dsp)==pair.sectors(c.dsp,old)
    pair.verify(v,c.dsp,old)
    return b,replace(c,vsb=v)

if __name__=='__main__':
    with isolated():
        b,c=candidate()
        print('OFFLINE ONLY',c.hashes)
        print('panel bytes',len(link.compile_panel(c.entries['panel_event'],link.STATE)[0]))
