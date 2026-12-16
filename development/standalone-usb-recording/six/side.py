from inventory import *
from dsp_duplex_layout import direct_jump,call
from dsp_r9_layout import stream_offset,CHECKSUM
from check_dsp_trace_observer import assemble
from envlab import ASM,OBJCOPY
from struct import pack,pack_into
HERE=Path(__file__).parent
def replace(d,addr,old,new):
 assert len(old)==len(new)
 i=stream_offset(d,addr,len(old))
 assert d[i:i+len(old)]==old,(hex(addr),d[i:i+len(old)].hex())
 d[i:i+len(old)]=new
def side(image,asm):
 raw=bytearray(image)
 base=0xe7f100
 code=bytearray(asm((HERE/'side.S').read_text()))
 for k,a in enumerate([0xe7f804,0xe9e8e6,0xe9e8e6,0xe9e910],1):
    off=code.index(pack('<2H',0xdead,k))
    code[off:off+4]=direct_jump(base+off,a)
 off=code.index(pack('<2H',0xdead,5))
 code[off:off+4]=direct_jump(base+off,0xe7f4a2)
 swi=code.index(asm('.text\nR3=0x52 (X); CC=R0==R3; R1=CC;\n'))
 replace(raw,0xe7f49e,bytes.fromhex('23e15100'),direct_jump(0xe7f49e,base+swi))
 replace(raw,0xe9e938,bytes.fromhex('51a00193d0a080b0'),call(0xe9e938,base+0x158)+bytes(4))
 assert len(code)<=452,len(code)
 replace(raw,base,extract_region(img,2,base,452),code.ljust(452,b'\0'))
 replace(raw,0xe9eb62,call(0xe9eb62,0xe7f804),call(0xe9eb62,base))
 replace(raw,0xe9eb6e,call(0xe9eb6e,base),call(0xe9eb6e,0xe9e63e))
 replace(raw,0xe7fd58,bytes.fromhex('d529'),bytes.fromhex('40a1'))
 replace(raw,0xe9e8e0,direct_jump(0xe9e8e0,0xe7f268),direct_jump(0xe9e8e0,base+0x24))
 replace(raw,0xffa04fe2,bytes.fromhex('10c814861b90049c11c01c8e'),asm('.text\nP0.L=0xf210; P0.H=0xe7; JUMP(P0); NOP;\n'))
 pack_into('<H',raw,CHECKSUM,0)
 pack_into('<H',raw,CHECKSUM,(-factory_word_sum(raw))&65535)
 assert factory_word_sum(raw)==0 and loaded_ranges(raw)==loaded_ranges(img)
 return bytes(raw)
def asm(s):
 with TemporaryDirectory() as d:return assemble(s,ASM,OBJCOPY,Path(d))
if __name__=='__main__':
 print('code',len(asm((HERE/'side.S').read_text())))
 print(sha256(side(img,asm)).hexdigest())
