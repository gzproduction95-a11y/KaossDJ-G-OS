from headers import *
from extract_dsp_region import extract_region as read
seg=((0xad4fda,0xad5928),(0xadca38,0xadf1d6),(0xafeda4,0xaffdc4),(0xb15000,0xb27150),(0xb05000,0xb15000),(0xb0079c,0xb00cd8),(0xad69fc,0xad6a42))
targets=(0xFFA08078, 0xFFA082C0, 0xFFA083A4, 0xFFA083DC, 0xFFA09BC4, 0xFFA0844C, 0x26A8, 0xFFA0ae46,0xffa07eac,0xffa0806a,0xffa07d70,0xffa0aee4)
def refs():
 for a,z in seg:
  d=read(buf,2,a,z-a)
  for i in range(0,len(d)-3,2):
   hi,lo=unpack_from('<HH',d,i)
   if (hi&0xfe00)==0xe200:
    v=(((hi&0xff)<<16|lo)^0x800000)-0x800000
    target=(a+i+v*2)&0xffffffff
    if not any(b<=target<e for b,e in seg) and (target<0x3100 or 0xad3a60<=target<0xb27150 or 0xe80000<=target<0xea1754 or target>0xff800000):yield 'direct',a+i,target
 for pc,t in imms(buf):
  if any(b<=pc<e for b,e in seg) and (0xffa00000<=t<0xffc00000 or 0xffc00000<=t<0xffe02000 or t in targets):yield 'indirect',pc,t
if __name__=='__main__':
 for kind,pc,t in refs():print('*' if t in targets else ' ',kind,hex(pc),hex(t))
