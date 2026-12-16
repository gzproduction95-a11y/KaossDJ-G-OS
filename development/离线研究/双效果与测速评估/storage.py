"""Read-only boot stream sizing using the T3.3 BIN. No image is emitted."""
from trial import raw,section,asm,d,bt
from check_dsp_trace_layout import header,loaded_ranges
from inspect_spi_dump import BLACKFIN_HEADER as H,BLACKFIN_FILL as F,BLACKFIN_FINAL as LAST
from dsp_r9_layout import CHECKSUM
from hashlib import sha256
def records(img,offset,end):
 while offset<end:
  flags,a,n,z=H.unpack_from(img,offset)
  flags &= 65535
  stop=offset+16+(0 if flags&F else n)
  yield offset,flags,a,n,z,img[offset:stop]
  offset=stop
 assert offset==end
def decode(seq):
 # Keep range discontinuities and reject accidental aliasing.
 out=[]
 for offset,f,a,n,z,data in seq:
  assert f in (1,1|F) and not (n%4 or a%4)
  if not out or out[-1][0]+len(out[-1][1])!=a:out.append((a,bytearray()))
  out[-1][1].extend(z.to_bytes(4,'little')*(n//4) if f&F else data[16:])
 return out
def compact(rows):
 # Instead of a LOAD, short FILL, LOAD sequence with three headers use
 # one unchanged contiguous byte sequence. Never cross another record.
 stream=bytearray();i=0;merged=0
 while i<len(rows):
  _,f,a,n,z,data=rows[i]
  if f==1 and not z:
   content=bytearray(data[16:])
   while i+2<len(rows):
    _,f1,a1,n1,z1,_=rows[i+1]
    _,f2,a2,n2,z2,data2=rows[i+2]
    if (f1,f2)!=(1|F,1) or z2 or n1>=32 or n1%4 or a1!=a+len(content) or a2!=a1+n1:break
    if len(content)+n1+n2>4096:break
    content+=z1.to_bytes(4,'little')*(n1//4)+data2[16:]
    i+=2;merged+=1
   data=header(1,a,len(content))+content
  stream+=data;i+=1
 return stream,merged
def check():
 st,spans=loaded_ranges(raw)
 end=st['end_exclusive']; assert set(raw[end:CHECKSUM])=={255}
 items=list(records(raw,st['entries'][1]['header_offset'],end))
 # Stay inside the ordinary preset-data records. Preserve physical offsets
 # outside this window, including other stage images interleaved in the stream.
 groups=[]
 current=[]
 for row in items:
  p,f,a,n,z,b=row
  if 0x105f4<=p<0x2b2cc and 0xae0b5e<=a<a+n<=0xafeb60 and f in (1,1|F):
   current.append(row)
  elif current:
   groups.append(current);current=[]
 assert not current
 print('BIN SHA256',sha256(raw).hexdigest(),'trailer',CHECKSUM-end)
 savings=[]
 for candidates in groups:
  start=candidates[0][0];endoff=candidates[-1][0]+len(candidates[-1][-1])
  assert sum(len(row[-1]) for row in candidates)==endoff-start
  reduced,m=compact(candidates)
  restored=decode(records(reduced,0,len(reduced)))
  assert restored==decode(candidates)
  for a,b in restored:assert b==section(a,len(b))
  saving=endoff-start-len(reduced)
  savings.append(saving)
  print('window',hex(start),hex(endoff),'original',endoff-start,'packed',len(reduced),'short fills merged',m,'unchanged decoded bytes',sum(len(b) for _,b in restored),'saving',saving)
 print('total',sum(savings),'largest',max(savings),'potential payloads after 16-byte header',sum(max(0,x-16) for x in savings))
 print('BTT base',len(asm(bt.source())),'FFT tables',1536,'FX fixture hook',len(asm(d.callback_hook())),'relocator',len(asm(d.relocate_asm(len(d.pointer_offsets(52))))),'pointer list',len(d.pointer_offsets(52))*2)
 print('existing load ranges inside reserved heap tail',sum(b-a for a,b in spans if 0xe7f100<=a<0xe80000))
if __name__=='__main__':check()
