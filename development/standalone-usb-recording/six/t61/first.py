"""A real, still-held pad must keep sounding on its first X or Y update.
The controller's physical gate, stock CC image, DSP pressure and real output
are independent observations. Test instruments do not set the CC image.
"""
from build60 import base
import audio, waits
from audio import C,engine,prepare,select,send,pump,start,stop,live,make_input,bench,STATE
from struct import unpack_from,iter_unpack
from math import log10,sqrt
from hashlib import sha256
from pathlib import Path
from sys import argv
from waits import isr

def cc(k,v):return send(k,v)+pump()
def bind(n):return engine.bind_factory(engine.preset(n))
fields=((STATE,40),(0xff803c20,2),(0xff803c70,4),(0xff8031b0,2),(0xe94134,1),(0xe94148,4),(0xff900098,4),(0xff801f10,4))
W=sum(z for _,z in fields)
def state(row):
    return (tuple(row[6:8]),row[4],row[37],tuple(row[40:42]),row[42],row[45],unpack_from('<H',row,46)[0],row[48],row[49:53].hex(),row[53:57].hex())
def trial(src=1, tail=52, n=1, order='xy', prints=True):
    im,put,code=prepare()
    jump,im[waits.HANDLER]=waits.fixture(12)
    put(waits.WAIT,jump); im[waits.LOG]=bytes(16)
    # One complete pair of quiet wheels followed by a single native pad press.
    code+=select(n)+pump()+bind(n)+waits.play(128)+cc(0x6e,127)
    code+=start(src,tail,64,64)+pump()+bind(tail)+waits.play(128)+stop(src)+waits.play(128)
    snap=C.readout(fields)
    code+=snap
    steps=[('tail',b'')]
    for i in range(2):
        steps.extend([('x',cc(12,15)),('y',cc(13,30)),('down',cc(0x5c,127)+(bind(n) if not i and n!=tail else b'')),('moveX',cc(12,16)),('moveY',cc(13,31)),('up',cc(0x5c,0))])
    for name,op in steps[1:]:
        code+=op+waits.play(112)+snap
    out=audio.execute(im,code+C.halfwords(0x6000,C.HALT),240000000)
    assert len(out)==W*len(steps),(len(out),W*len(steps))
    rows=[out[i:i+W] for i in range(0,len(out),W)]
    if prints:
        print('event / cached XY, pad bits, tail / stock XY, gate, hold / pressure, event, data, effective')
        for (label,_),row in zip(steps,rows):print(label,state(row))
    return rows
def check(rows):
    assert rows[0][37]==1 and not rows[0][4]
    for i in (3,4,5,9,10,11):
        assert rows[i][4]&1
        assert rows[i][46:48]==b'\xff\xff',('physical pad held but released inside DSP on event',i,state(rows[i]))
    assert rows[6][46:48]==rows[12][46:48]==bytes(2)
    print('PASS both contacts stay engaged through X/Y motion')
if __name__=='__main__':
    with base.isolated():
        audio.b,audio.c=base.candidate()
        print('target',audio.c.hashes)
        rows=trial()
        check(rows)
