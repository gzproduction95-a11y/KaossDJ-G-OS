"""Exercise the production dry bridge and ramp with deterministic stereo samples."""
import audio
from audio import C,engine,prepare,select,send,pump,start,stop,execute,STATE
from build58 import base,dispatch,isr
from side import asm
from struct import pack,unpack

DRY=isr.DATA+0x908
WET=isr.DATA+0x918

def bridge():
    # Run the production dispatcher. The mixer stub writes the selected
    # reference wet samples, trapping any unintended use during loading.
    args=[(0x7fffff00,-0x7fffff00),(-0x7fffff00,0x7fffff00),
          (0x31415900,0x14142100),(-0x29979200,-0x16180300)]
    image={isr.BASE:dispatch(),STATE:bytes(40),0xcc902c:bytes(8),0xfc0000:bytes(1024),
           DRY:bytes(8),WET:bytes(8),0xcc9300:bytes(8)}
    image[isr.MIX]=asm(f""".text
{isr.copy_stereo(0xcc9300,WET)}
RTS;
""")
    def put(address, data):
        writes = ''.join(f'R0={byte} (Z); B[P1++]=R0;\n' for byte in data)
        return asm('.text\n'+isr.load('P1',address)+'\n'+writes)
    code=C.constant(14,C.STACK-128)
    for index,dry in enumerate(args):
        wet=args[index^1]
        code+=put(DRY,pack('<2i',*dry))+put(0xcc9300,pack('<2i',*wet))
        code+=put(STATE+14,b'\1')+put(STATE+36,b'@')
        for _ in range(3):
            code+=C.call(isr.BASE)+C.readout(((WET,8),(STATE+36,1)))
        code+=put(STATE+14,b'\0')
        for _ in range(65):
            code+=C.call(isr.BASE)+C.readout(((WET,8),(STATE+36,1)))
    code+=C.halfwords(0x6000,C.HALT)
    out=execute(image,code,9_000_000)
    assert len(out)==len(args)*68*9
    for index,dry in enumerate(args):
        wet=args[index^1]
        for i in range(68):
            left,right,ramp=unpack('<iiB',out[(index*68+i)*9:(index*68+i+1)*9])
            k=max(0,min(64,i-2))
            expected=tuple((d>>6)*(64-k)+(w>>6)*k for d,w in zip(dry,wet))
            assert (left,right,ramp)==(*expected,64-k),(index,i,left,right,ramp,expected)
    print('PASS loading dry bridge and 64-sample ramp, signed and opposite-polarity stereo; 272 output frames')

def restore():
    for native,target in ((52,52),(52,42),(58,17),(1,69)):
        image,put,code=prepare()
        code+=select(native)+pump()+engine.bind_factory(engine.preset(native))
        code+=start(1,target)+pump()+C.readout(((STATE,40),))
        code+=stop(1)+C.readout(((STATE,40),))+C.halfwords(0x6000,C.HALT)
        out=execute(image,code,140_000_000)
        assert len(out)==80
        assert out[8]==2 and out[48]==0
        assert out[14]==out[54]==0 and out[36]==out[76]==64
        a,b=unpack('<II',out[24:28]+out[64:68])
        assert b-a==int(native!=target),(native,target,a,b)
        print('PASS release restores native program, reload count',native,target,b-a)

with base.isolated():
    audio.b,audio.c=base.candidate()
    print(audio.c.hashes)
    bridge()
    restore()
