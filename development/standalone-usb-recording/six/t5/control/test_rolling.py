from verify import *
from rolling import *
def trial(n,alt):
    g=fixture(True,48000).copy()
    # Numbered stereo ramp, with zero input throughout the test playback.
    ramp=b''.join(pack('<hh',2000+(i%11000),-16000+(i%6000)) for i in range(65536))
    g[RING]=ramp
    c=init()+fx.absolute_write(HEAD,18924)+fx.absolute_write(HEAD+4,COUNT)
    if alt:
        c+=load_shadow(n)
    else:
        c+=C.call(0xadee8c,n-1)+engine.bind_factory(engine.preset(n))+C.call(ENTRY+0x40,n-1)
        c+=xy(106,116,True,lambda v:v)+C.call(0xade4aa,127)
    base=map_slots(n)[0 if n==66 else 1] if alt else d.HISTORY+(n!=66)*BANK
    first=base if n==66 else base+384000-4
    c+=C.readout(((first,4),(first+384000,4)))
    g[0x50000]=player(alt)
    frames=4096
    c+=step(0,frames)+readout(frames//2)+C.halfwords(0x6000,C.HALT)
    data=run(g,c,140000000)
    endpoints=unpack_from('<4h',data)
    L,R=unpack_from('<2h',ramp,18923*4)
    assert (endpoints[0],endpoints[2])==(R,L) if n==66 else (endpoints[1],endpoints[3])==(L,R),endpoints
    buf=data[8:]
    return n,alt,endpoints,sum(1 for x, in iter_unpack('<i',buf) if x),sha256(buf).hexdigest()[:16]
def capture():
    g=fixture(True,48000).copy()
    c=init()+d.preset(engine,52,(80,116),127)
    g[0x100000]=make_input(768)
    # Force a wrap to catch mismatched L/R and rollover at byte 0x1000000.
    c+=fx.absolute_write(HEAD,65535)
    g[0x50000]=player(False).replace(C.constant(9,0xffa03276),C.constant(9,isr.BASE))
    assert g[0x50000]!=player(False)
    c+=step(0,256)+C.readout(((HEAD,8),(RING+65535*4,4),(RING,255*4)))+readout(128)+C.halfwords(0x6000,C.HALT)
    buf=run(g,c,34000000)
    assert unpack_from('<2I',buf)==(255,256)
    assert buf[8:1032]==b''.join(pack('<hh',a>>16,b>>16) for a,b in iter_unpack('<ii',buf[1032:]))
    assert any(buf[8:1032])
    print('capture passed, wrap and L/R')
if __name__=='__main__':
    print(target()[1].hashes); capture()
    for n in PROGRAMS:
        a,b=trial(n,False),trial(n,True)
        print(a,b)
        assert a[3]>1000 and a[3:]==b[3:]
