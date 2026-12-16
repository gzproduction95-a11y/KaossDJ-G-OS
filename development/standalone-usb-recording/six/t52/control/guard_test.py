"""Check elapsed timing control on virtual BF, force stalls only in a sandbox."""
from audio52 import *
import watch
from candidate52 import HOME
from side import direct_jump
def exercise(c):
    image,put,ctl=prepare()
    # Run both real probe trampolines; substitute only the work and duration.
    put(watch.IN,asm('.text\n RTS; NOP;\n'))
    put(watch.STOCK,asm('.text\n RTS; NOP;\n'))
    assert extract_region(c.dsp,2,watch.BASE,len(image[watch.BASE]))==image[watch.BASE]
    ctl+=start(1,52)+pump()+start(2,75)+pump()
    def tick(n):
        pause=asm(f'''.text
{load('P1',n)}
LSETUP(idle_span,idle_span) LC0=P1;
idle_span: NOP;
''')
        return (C.call(0xe7a002)+pause+C.call(0xe7a004)
                +C.readout(((MODE,4),(STATE+36,28),(0xe79110,16))))
    ctl+=tick(50)+tick(50000)+tick(100)+tick(50000)+tick(50000)+tick(150)
    ctl+=send(0x5f,127)+pump()+tick(130)+send(0x5f,0)+pump()
    ctl+=stop(2)+start(2,34)+pump()+tick(250)+stop(1)+stop(2)+tick(130)
    ctl+=C.halfwords(0x6000,C.HALT)
    rows=list(iter_unpack('<12I',run(image,ctl,400000000)))
    for row in rows: print('watch',row[0],hex(row[1]),row[2:6],hex(row[8]),row[9:])
    assert [r[0] for r in rows]==[2,2,2,2,0,0,0,2,0]
    assert [r[1]>>24 for r in rows]==[0,1,0,1,0,0,0,0,0]
    assert [r[3] for r in rows]==[0]*4+[1]*5
    assert [r[1]>>16 & 255 for r in rows]==[0]*4+[1]*3+[0,0]
    assert all(r[8]>>16==0x5232 and r[2:5]==r[9:] and not r[5] for r in rows)
    print('PASS isolated overrun tolerated, two consecutive late blocks bypass aux, no HOLD rearm, fresh press works')
if __name__=='__main__':
    with isolated():
        _,c=candidate()
        print('build',c.hashes)
        exercise(c)
