from inspect_bfin import *
from check_dsp_trace_layout import *
import re
stream,ranges=loaded_ranges(img)
def room():
 print([(hex(a),hex(b)) for a,b in ranges if 0xe70000<=a<0xe80000])
 p=stream['entries'][1]['header_offset']
 while p<stream['end_exclusive']:
    flags,target,n,_=BLACKFIN_HEADER.unpack_from(img,p)
    end=p+16+(0 if flags&BLACKFIN_FILL else n)
    if end>p+16:
        for match in re.finditer(rb'(?:\x00{84,}|\xff{84,})',img[p+16:end]):
            a=match.start()
            print(hex(p),hex(target+a),len(match.group()),hex(a+p+16))
    p=end
if __name__=='__main__':room()
