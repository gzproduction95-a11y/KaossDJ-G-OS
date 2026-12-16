from inspect_spi_dump import *
from struct import unpack_from
from pathlib import Path
buf=(Path(__file__).resolve().parents[4]/"固件交付/DualDeck-T5/DualDeck_T5_DSP.bin").read_bytes()
def blocks(buf):
 off=0
 while off+16<=len(buf):
  flags,target,n,arg=BLACKFIN_HEADER.unpack_from(buf,off)
  if flags>>24!=0xad:break
  p=off+16
  yield (off,flags&65535,target,n,arg,buf[p:p+n] if not flags&BLACKFIN_FILL else b'')
  off=p+(0 if flags&BLACKFIN_FILL else n)
  if flags&BLACKFIN_FINAL:break
def imms(buf):
 for off,flags,a,n,arg,data in blocks(buf):
  for i in range(0,len(data)-7,2):
   op,lo,op2,hi=unpack_from('<4H',data,i)
   if 0xe100<=op<=0xe11f and op2==op+64:yield a+i,(hi<<16)|lo
if __name__=='__main__':
 for off,flags,a,n,arg,data in blocks(buf):print('%05x %04x %08x %08x %08x'%(off,flags,a,a+n,arg))
 print('Indirects')
 for pc,v in imms(buf):
  if 0xffe00000<=v<0xffe02000 or 0xffc00000<=v<0xffc00030:print('%08x %08x'%(pc,v))
