import check as m
from build import *
from struct import unpack
m.vsb=next((ROOT/'固件交付/DualDeck-T1').glob('*.vsb')).read_bytes()
m.target=next((ROOT/'固件交付/DualDeck-T1').glob('*.bin')).read_bytes()
m.boot=base.read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')
m.stage=m.target[0x80000:0x80d84]
s=m.session()
c,p=s.cpu,s.pipe
def run(addr,a=0,b=0):
    c.reg_write(m.UC_ARM_REG_R0,a);c.reg_write(m.UC_ARM_REG_R1,b)
    p.service(addr)
def event(n,v):
    i=len(s.link.wire)
    run(0x7780,v<<24|n<<8);run(0x76d0)
    print(hex(n),v,s.link.wire[i:].hex(),m.read(c,0x20000e70,16).hex(),m.read(c,0x20000f0b,1).hex())
print('midi',hex(m.word(c,0xb260)),m.read(c,m.word(c,0xb260),64).hex())
run(0x7a84);run(0x76d0)
for n,v in [(8,70),(9,101),(7,127),(7,0),(0x18,127),(0x18,0),(7,127),(7,0),(6,1),(0x17,127),(0x17,0)]:event(n,v)
print('midi',m.read(c,m.word(c,0xb260),64).hex())
run(0xb2e8);run(0xb270,0,248);run(0xb33c)
print('after',m.read(c,m.word(c,0xb260),64).hex(),m.read(c,m.word(c,0xb260)+224,16).hex())
