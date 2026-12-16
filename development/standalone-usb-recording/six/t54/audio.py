from audio52 import *
from build54 import candidate,isolated
from pathlib import Path
from struct import unpack_from
from verify_fx import run as execute
def prepare(route=3):
    image,put,ctl=bench.setup_standalone(engine,48000)
    for a,z in BASE_RANGES:
        if 0xe78000<=a<0xe80000:image[a]=bytearray(extract_region(c.dsp,2,a,z-a))
    for a,z in b.blocks.items():image[a]=bytearray(extract_region(c.dsp,2,a,z if type(z)==int else len(z)))
    for a,data in b.patches.items():
        assert extract_region(c.dsp,2,a,len(data))==data
        if a<0xe78000 or a>=0xe80000:put(a,data)
    model(put)
    for addr in (0xffa0ae46,0xffa07eac,0xffa0806a,0xffa07d70,0xffa0aee4):
        put(addr,C.halfwords(0x6000,0x0010))
    put(0xff803db0,b'\x01\0\0\0')
    put(0xff803b74,pack('<I',route))
    return image,put,ctl

def meta():return C.readout(((STATE,40),))
def single(n):
    img,put,ctl=prepare()
    source=1+n%8
    ctl+=start(source,n,64,52)+pump()+meta()+move(source,22,75)+pump()+meta()+stop(source)+meta()+C.halfwords(0x6000,C.HALT)
    rows=list(iter_unpack('<10I',execute(img,ctl,140000000)))
    assert len(rows)==3 and all((r[2]&255,r[3]&255,r[7]>>24)==(source+1,n-1,n-1) and r[7]==r[8] for r in rows[:2]),(n,rows)
    assert rows[1][7]&0xffffff==(75<<16|22<<8|source+1) and rows[2][2]&255==rows[2][7]==0,(n,rows)
def repeated(n=52):
    img,put,ctl=prepare()
    ctl+=select(n)+send(0xc,64)+pump()+send(0xd,64)+pump()+send(0x5c,127)+pump()+send(0x6e,127)+pump()
    want=[]
    for i in range(50):
        k=i%8+1;fx=[42,52,34,75,14,1,63,48][i%8]
        ctl+=start(k,fx)+pump()+meta()
        want.append((k+1,fx))
    ctl+=stop(1)+meta()+stop(k)+meta()+send(0x5c,0)+pump()+meta()+C.halfwords(0x6000,C.HALT)
    rows=list(iter_unpack('<10I',execute(img,ctl,900000000)))
    assert [(r[2]&255,(r[7]>>24)+1) for r in rows[:50]]==want
    assert rows[50]==rows[49] and not rows[51][7] and rows[51][1]&4 and not rows[52][1]&4
    print('PASS DSP x50, stale release ignored, central resumes, all off',n)
if __name__=='__main__':
 with isolated():
    b,c=candidate()
    print(c.hashes)
    single(42); repeated()
    for n in range(1,87):single(n)
    print('PASS DSP 86/86')
