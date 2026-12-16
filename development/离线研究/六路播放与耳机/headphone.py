"""Offline Blackfin audio-buffer experiment. Does not talk to a device."""
from pathlib import Path
import sys
from struct import unpack
from hashlib import sha256
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'standalone-usb-recording'))
from check_dsp_mix import (A,B,SILENCE,OBJECT,constant,call,halfwords,readout,HALT,
                            initialize,make_elf,ENTRY,run_elf,SIM_OPTIONS,REGIONS,extract_region)
raw=(root/'固件交付/KDP8-R10.3/KDP8_R10.3_DSP.bin').read_bytes()
assert sha256(raw).hexdigest()=='c7c1d93ccba8db04cba619cb272d9eb63c78a6bca2b77cb3157f382019331b4a'
stock={a:extract_region(raw,2,a,n) for a,n in REGIONS}

def put(a,x):
    return constant(8,a)+constant(0,x)+halfwords(0x9300)

def run(tag=SILENCE, balance=0, volume=127, master=127, cue=127, music=True,fx=False, second=False):
    low,prog,regions=initialize(stock,A if music else SILENCE,B if music else SILENCE,3,master,False,0x10000000 if fx else None)
    # R10.3's existing Tremolo handler and reset flag are outside the stock regions.
    for a,n in ((0xe7f480,176),(0xe7f300,372)):
        regions[a]=extract_region(raw,2,a,n)
    for target,x in [(0xe9e008,volume),(0xe9e022,balance),(0xe9e076,cue if not second else 0),(0xe9e050,cue if second else 0)]:
        prog+=call(target,x)
    # Simulate settled mixer coefficients, as in the existing Master fixture.
    for i in range(5):
        prog+=constant(9,0xff803cf4+i*4)+halfwords(0x9108)
        prog+=constant(9,0xff803c98+i*4)+halfwords(0x9308)
    prog+=call(0xe9e3fc,OBJECT)
    # Input is injected in *modeled memory* AFTER mixing and BEFORE monitor processing.
    for j,v in enumerate(tag):prog+=put(0xff900000+32*second+4*j,v)
    prog+=call(0xe9e63e,OBJECT)
    fields=((0xff900040,64),(0xff8000c0,64),(0xff800240,64),(0xff803c98,24))
    prog+=readout(fields)+halfwords(0x6000,HALT)
    low[:len(prog)]=prog
    elf=make_elf([('.harness',ENTRY,low)]+[(f'.dsp_{a:x}',a,x) for a,x in regions.items()])
    values=unpack('<54i',run_elf(sys.argv[1],SIM_OPTIONS,elf,216))
    return values[:8],values[8:16],values[17:32:2],values[33:48:2],values[48:]
if __name__=='__main__':
    tag=(0x00040000,-0x00080000,0x00100000,0,-0x00080000,0x00020000,0,0x00010000)
    for second in (False,True):
        for fx in (False,True):
            def test(signal=tag,**kw):
                v=run(signal,second=second,fx=fx,**kw)
                assert v[1]==v[2]
                return v[:4]
            baseline=test(SILENCE)
            full=test()
            quiet=test(volume=32)
            silent=test(volume=0)
            closed=test(cue=0)
            opposite=test(balance=127)
            assert any(full[3]) and full[3]!=baseline[3]
            assert not any(silent[3]) and not any(closed[3])
            assert opposite[3]==test(SILENCE,balance=127)[3]
            assert 0<max(map(abs,quiet[3]))<max(map(abs,full[3]))
            assert all(r[:3]==baseline[:3] for r in (full,quiet,silent,closed,opposite))
            muted=test(master=0)
            assert muted[0]==full[0] and not any(muted[1]) and muted[3]==full[3]
            isolated=test(music=False)
            assert not any(isolated[0]+isolated[1]) and isolated[3]==full[3]
            print('PASS: buffer',hex(0xff900000+32*second),'tremolo',fx,
                  'monitor peak',max(map(abs,full[3])),'quiet peak',max(map(abs,quiet[3])))
