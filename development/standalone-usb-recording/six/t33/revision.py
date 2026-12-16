"""Rebuild T3, then change only its ARM automatic tempo commit and image checksum."""
from candidate import *
import candidate
parent_build=candidate.build6
HERE33=Path(__file__).resolve().parent
T3=ROOT/'固件交付/DualDeck-T3'
ORIG=('07e7770a303cf6a8f62ba4a960e8bfbd108b42576e57f122b76029622bea81cf','8cd0cfe9de07b1262823da3c4e2480e7570882d6669bff8b020564626548a00b')
def build6():
    v,b,*rest=parent_build()
    assert (sha256(v).hexdigest(),sha256(b).hexdigest())==ORIG
    assert v==next(T3.glob('*.vsb')).read_bytes() and b==next(T3.glob('*.bin')).read_bytes()
    image=bytearray(v)
    def offset(addr):return addr-APP_ADDRESS+256
    for name,entry,end in [('tap',0xdbd0,0xdc24),('scale',0xdc38,0xdc8e)]:
        assert image[offset(entry):offset(end)]==assemble(beat.HERE/(name+'.S'))
    code=assemble(HERE33/'snap.S')
    assert 0xfa88+14+18<=0xdc24+len(code)<=0xfaac
    assert not any(code[16:0xdc8e-0xdc24]) and not any(code[0xdc9c-0xdc24:0xfa88-0xdc24])
    for a,z in [(0xdc24,0xdc34),(0xdc8e,0xdc9c),(0xfa88,0xdc24+len(code))]:
        image[offset(a):offset(z)]=code[a-0xdc24:z-0xdc24]
    pack_into('<H',image,270,0)
    pack_into('<H',image,270,-sum(x for x, in iter_unpack('<H',image[256:]))&65535)
    assert len(image)==len(v) and {hex(i-256+APP_ADDRESS&~1023) for i,(x,y) in enumerate(zip(v,image)) if x!=y}=={'0x5000','0xdc00','0xf800'}
    return bytes(image),b,*rest
if __name__=='__main__':
    v,b,*_=build6()
    print(sha256(v).hexdigest(),sha256(b).hexdigest())
