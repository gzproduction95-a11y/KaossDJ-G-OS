"""Offline integration branch. All binary results stay in memory during tests."""
from build import *
from unittest.mock import patch
import build as beat
from side import side
from mirrors import app as t2_app
from recovery_resident_data import DUPLEX_SECTORS
from struct import unpack_from
from inspect_spi_dump import factory_word_sum
D=Path(__file__).resolve().parent
def six(stock):
 cfg=bytearray(four(stock))
 assert cfg[35:37]==b'\4\x33' and cfg[151:154]==b'\x04\x03\x18'
 cfg[35:37]=b'\x06\x3f'
 cfg[151:154]=b'\x06\x02\x10'
 return bytes(cfg)
def link(stock,folder):
 # Pad immediately before the entry veneers to keep descriptor address fixed.
 compile_stage=base.compile_runtime
 def aligned(tmp,source):
    rt,sym=compile_stage(tmp,source)
    assert len(rt)<=2240,len(rt)
    return rt.ljust(2240,b'\0'),sym
 with patch.object(base,'compile_runtime',aligned):
    out=base.link_mcu_stage(stock,folder,source='six/runtime.c',configuration=four,stack_floor=FLOOR)
 assert out[1]['DESCRIPTOR']==0x20005944 and len(out[0][0])==4092
 return out
def build6():
 orig=base.add_duplex_selector
 def modified(prior,asm):
    img,entry,regions=orig(prior,asm)
    return side(img,asm),entry,regions
 with TemporaryDirectory() as temp,patch.object(base,'add_duplex_selector',modified):
    folder=Path(temp)
    vsb,target,stage,boot,regions,entries=base.build(lambda code:blackfin(code,ASM,OBJCOPY,folder),folder,linker=link)
 app=bytearray(vsb[256:])
 def get(a,b):return app[a-APP_ADDRESS:b-APP_ADDRESS]
 def put(a,data):app[a-APP_ADDRESS:a-APP_ADDRESS+len(data)]=data
 for a,b in ((0x7780,0x7784),(0xdbcc,0xdc9c),(0xea38,0xea68)):
    put(a,t2_app[a-APP_ADDRESS:b-APP_ADDRESS])
 branch=assemble(beat.HERE/'guard.S',("GUARD=0xea38",f"PANEL_ENTRY={entries['panel_event']:#x}"))
 put(0xea38,branch)
 assert get(0xfb5c,0xfb98)==boot[0x4714:0x4750] and get(0xfb98,0xfbfe)==boot[0x484c:0x48b2]
 assert get(0xfbfe,0xfc00)==boot[0x48b2:0x48b4] or get(0xfbfe,0xfc00)==bytes(2)
 for at in [0xf8d8,0xf8dc,0xf8e0,0xf8ec,0xf8f0,0xf93c]:
    old=unpack_from('<I',get(at,at+4))[0]
    new=old-0xfb5c+0x4714 if old<0xfb98 else old-0xfb98+0x484c
    assert get(old,old+app[old-APP_ADDRESS])==boot[new:new+app[old-APP_ADDRESS]]
    put(at,pack('<I',new))
 def putasm(a,b,name):
    code=assemble(D/(name+'.S'))
    assert a+len(code)<=b,(name,len(code),b-a)
    put(a,code)
 putasm(0xfb5c,0xfc00,'pack')
 assert get(0xe0f8,0xe1f0)==boot[0x4174:0x426c]
 put(0xe0f8,thumb_branch(0xe0f8,0x4174))
 putasm(0xe0fc,0xe12c,'load')
 # The console read-only R9 observer is replaced, leaving the stock setup guard.
 assert get(0xf580,0xf584)==pack('<I',0xf21d)
 put(0xf580,pack('<I',base.GUARD_BASE+1))
 putasm(0xf21c,0xf2dc,'pulse')
 for a,b,alias in [(0xdfb8,0xdffc,0x3fb4),(0xe12c,0xe160,0x41a8),(0xe160,0xe192,0x41dc),(0xe192,0xe1c2,0x420e),(0xe1c2,0xe1f0,0x423e)]:
    assert get(a,b)==boot[alias:alias+b-a]
    put(a,thumb_branch(a,alias))
 m=assemble(D/'meter.S')
 assert m[64:0x174]==bytes(0x174-64) and len(m)<=0x174+48,(len(m),m[64:76].hex())
 put(0xdfbc,m[:64]);put(0xe130,m[0x174:])
 q=assemble(D/'panel.S')
 for a,b in [(0,46),(50,94),(98,140)]:
    assert q[b:b+4] in (b'',bytes(4)),q[b:b+4]
    put(0xe164+a,q[a:b])
 assert len(q)<=140
 assert get(0xfa88,0xfad8)==boot[0x47bc:0x480c]
 putasm(0xfa88,0xfad8,'finish')
 assert get(0xd318,0xd322).hex()=='0120c8f80000bde8f081'
 put(0xd318,thumb_branch(0xd318,0xe0fc,link=True))
 put(0xd31c,bytes.fromhex("00bf"))
 pack_into('<H',app,14,0)
 pack_into('<H',app,14,-sum(n for n, in iter_unpack('<H',app)) & 65535)
 assert len(app)==len(t2_app) and get(0xc800,0xcc00)==t2_app[0x7800:0x7c00]
 assert factory_word_sum(target)==0
 ref=next(PRIOR.glob('*.bin')).read_bytes()
 diff={i for i in range(0,len(target),4096) if ref[i:i+4096]!=target[i:i+4096]}
 assert diff<=set(DUPLEX_SECTORS)
 return vsb[:256]+app,target,stage,boot,entries
if __name__=='__main__':
 v,b,s,*_=build6()
 print('offline',len(s),sha256(v).hexdigest(),sha256(b).hexdigest())
