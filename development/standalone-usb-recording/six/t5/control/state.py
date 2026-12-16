from independent import *
def state(n,alt,cnt=0,phase=0):
 g=image()
 g[0xad3000][0xade9e2-0xad3000:0xade9e6-0xad3000]=bytes(4)
 a,b=(DATA,WORK) if alt else (0xff800000,0xff900000)
 g[0x50000]=player(alt);g[0x100000]=make_input(128*4)
 c=setup()+(prepare(n,106,116) if alt else d.preset(engine,n,(106,116),127))
 for i,(u,v,gate) in enumerate([(106,116,1),(63,17,1),(63,17,0),(10,60,1)]):
    if i>phase:break
    if i:c+=xy(u,v,gate,new if alt else lambda x:x)
    if i==phase and cnt==0:break
    c+=C.constant(0,0x100000+i*8*128)+C.constant(1,128 if i!=phase else cnt)+C.constant(2,0x4000000+i*8*128)+C.call(0x50000)
 for addr in [a,b,GLOBAL if alt else 0xe93800]:
    c+=asm(f'''.text
{load("P1",addr)}
{load("P0",0x4000 if addr in (a,b) else 0x4b0)}
LSETUP(rd,wr) LC0=P0;
rd: R0=B[P1++] (Z);
wr: OUTC R0;
''')
 return run(g,c+C.halfwords(0x6000,C.HALT),25000000)
def check(n,frames=0,phase=0):
 u,v=state(n,False,frames,phase),state(n,True,frames,phase)
 for i,((x,),(y,)) in enumerate(zip(iter_unpack('<I',u),iter_unpack('<I',v))):
    if new(x)==y:continue
    if 0x60b850<=x<0x60b850+5*768000 and y in SLOTS:continue
    print('%04x %08x %08x'%(4*i,x,y))
if __name__=='__main__':
 import sys
 check(*map(int,sys.argv[1:]))
