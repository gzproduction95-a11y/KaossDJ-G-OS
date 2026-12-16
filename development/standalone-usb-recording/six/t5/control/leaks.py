from independent import *
def leaks(n,phase=3):
 g=image()
 g[0xad3000][0xade9e2-0xad3000:0xade9e6-0xad3000]=bytes(4)
 def snap():
  c=b''
  for addr,l in [(0xff800000,0x2900),(0xff900000,0x1400),(0xe93800,0x500)]:
    c+=asm(f'''.text
{load("P1",addr)}
{load("P0",l)}
LSETUP(rd,wr) LC0=P0;
rd: R0=B[P1++] (Z);
wr: OUTC R0;
''')
  return c
 read=snap()
 c=setup()+d.preset(engine,1,(64,64),127)+read
 p=prepare(n,106,116); s=xy(106,116); j=p.find(s)
 c+=p[:[j-16,j,j+len(s),len(p)][phase]]+read+C.halfwords(0x6000,C.HALT)
 buf=run(g,c,25000000)
 a,b=buf[:len(buf)//2],buf[len(buf)//2:]
 return [(hex(i*4 if i<0x2900//4 else i*4-0x2900+0x4000),hex(x),hex(y)) for i,((x,),(y,)) in enumerate(zip(iter_unpack('<I',a),iter_unpack('<I',b))) if x!=y]
if __name__=='__main__':
 import sys
 for i in map(int,sys.argv[1:]):print(i,leaks(i)[:10])
