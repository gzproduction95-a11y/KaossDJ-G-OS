"""Chain simulated MCU output into the R10.3 callback, adding only test RAM to ELF."""
from envlab import HERE,ASM,OBJCOPY,SIM
from monitor import raw,adapter,ADAPTER,TAP,CURSOR,BUF,direct_jump
from check_dsp_master_runtime import (banks,source,fixture,OPTIONS,run_elf,read_block,
    load,assemble,extract_region)
from check_dsp_master_block_gate import session_frame
from check_dsp_trace_layout import loaded_ranges
from check_r5_wiring import route_returns
from check_r6_hardware_marker import read_trace
from pathlib import Path
from tempfile import TemporaryDirectory
from struct import pack_into,unpack_from
from source_vectors import frames,pack6
from functools import lru_cache
import json
N=112
START=60
TAGS=json.loads((HERE/'mcu_vectors.json').read_text())
for mute,group in enumerate(TAGS,-1):
    assert group==[pack6(f) for f in frames(mute)]
assert len(TAGS)==7
MARKER=read_trace()
def split(cue):
    # The simulated board carries 4 x 24 bits. Recover both stereo decks
    # and the extra stereo pair on Blackfin. Tag A as in the R10.3 receiver.
    setup=f'''
{load('P0',CURSOR)} {load('P1',BUF)} [P0]=P1;
{load('P0',0xff803c98)}
{load('R0',0x7fffffff)}
R1=0;
[P0]={'R0' if cue&1 else 'R1'}; [P0+4]={'R0' if cue&2 else 'R1'};
[P0+8]=R0; [P0+12]=R1; [P0+16]=R0; [P0+20]=R0;
R0={START} (Z); CC=R7<R0 (IU); IF CC JUMP inactive;
{load('P0',0xff800000)} {load('P2',0xff800180)}
'''
    for k in range(4):
        for p in ('P0','P2'):
            setup+=f'''
R0=[{p}]; R1=[{p}+8];
R2=R0 << 16; R2 >>= 24; R2 <<= 8;
R3=R1 << 16; R3 >>= 24; R2=R2|R3; R2 <<= 16; [P1++]=R2;
R0 >>= 16; R0 <<= 16; R1 >>= 16; R1 <<= 16;
'''
            if p=='P0':
                setup+=f'R2={k<<8} (Z); R0=R0|R2; R2={(k^3)<<8} (Z); R1=R1|R2;\n'
            setup+=f'[{p}]=R0; [{p}+8]=R1; {p}+=16;\n'
    return setup+'''JUMP pass;
inactive: R0=0;
.rept 8
[P1++]=R0;
.endr
pass: NOP;
'''

@lru_cache(None)
def replay(mute=-1,cue=0,fx=False,master=127,baseline=False,bootfx=None):
    image,extra=source(raw)
    for a,b in loaded_ranges(raw)[1]:
        if 0xe7f100<=a<0xe80000:extra[a]=extract_region(raw,2,a,b-a)
    image[0xffa00000]=bytearray(image[0xffa00000])
    image[0xffa00000][0x4fe2:0x4fe6]=direct_jump(TAP,ADAPTER)
    extra[ADAPTER]=adapter()
    samples,_=banks(28,N,count=N,constant_gain=8192)
    route_returns(samples)
    for i in range(161,N*4):
        block,step=divmod(i,4)
        at=block*128+step*16
        for ch in (0,1):
            pack_into('<i',samples,at+8*ch,MARKER[2*((step-1)%4)+ch]<<8)
        if block>=START:
            j=i-4*START
            if j>=192:continue
            for l,v in enumerate(TAGS[mute+1][j]):
                pack_into('<I',samples,at+(l//2)*64+(l%2)*8,(v<<8)|(5 if l%2==0 else 0))
    commands=[(0,0xb6,0x70,127)]+[(1,*msg) for msg in session_frame(1,8192,65)]
    commands += [(i,0xb6,0x75,0x4d) for i in (26,36,52,66,94)]
    if bootfx is not None:
        panel=json.loads((HERE/'panel_events.json').read_text())
        for idx,k in enumerate(('fxA','fxB')):
            if bootfx&(1<<idx):
                commands.append((2,*bytes.fromhex(panel[k]['commands'][0])))
        commands.sort(key=lambda row: row[0])
    with TemporaryDirectory() as temp:
        def asm(content):
            if 'ready: ' in content:
                front=split(cue)
                if baseline:
                    # Reference: emulate A marker and B alignment without low payload bits.
                    front=front.replace('R2 <<= 16; [P1++]=R2;','R2=0; [P1++]=R2;')
                # Keep short branch displacement valid with a nearby exit.
                front=front.replace('IF CC JUMP inactive;', 'IF !CC JUMP enabled; JUMP.L inactive; enabled: NOP;')
                front+=read_block('P0',BUF,32)
                content=content.replace('ready: ','ready: '+front)
            return assemble(content,ASM,OBJCOPY,Path(temp))
        elf=fixture(image,extra,None,asm,samples,28,N,3 if fx and bootfx is None else 0,fx,
                    configured=True,installed=True,gate_commands=commands,blocks=N,master=master,inspect=((0xff803b74,4),))
    opts=[x for x in OPTIONS if not x.startswith('--watch-cycles-break')]
    res=run_elf(SIM,opts+['--watch-cycles-break=100000000'],elf,N*224+404)
    mode=unpack_from('<I',res,len(res)-4)[0]
    if bootfx is not None:assert mode==bootfx,(mode,bootfx)
    row=[unpack_from('<56i',res,i*224) for i in range(START,START+48)]
    hp=[v for r in row for v in r[:8]]
    expected=[x<<16 for f in frames(mute) for x in f[4:]]
    assert hp==([0]*384 if baseline else expected)
    row=row[4:-2]
    assert all(r[40::2]==tuple(x&~255 for x in r[8:16]) for r in row)
    return tuple(tuple(x for r in row for x in r[s]) for s in
        (slice(8,16),slice(16,24),slice(40,56,2),slice(41,56,2)))

def check():
    for fx in (False,True):
        full=replay(fx=fx)
        assert all(any(x) for x in full)
        assert full[:3]==replay(fx=fx,baseline=True)[:3]
        zero=replay(fx=fx,master=0)
        assert zero[0]==full[0] and zero[2:]==full[2:] and not any(zero[1])
        for mute in range(6):
            changed=replay(mute,fx=fx)
            if mute<4:
                assert changed[0]!=full[0] and changed[2]!=full[2]
                assert changed[3]==full[3]
            else:
                assert changed[:3]==full[:3] and changed[3]!=full[3]
                keep=1-(mute-4)
                assert changed[3][keep::2]==full[3][keep::2]
        for cue in range(1,4):
            on=replay(cue=cue,fx=fx)
            assert on[:3]==full[:3]
            assert on[3]!=full[3] and on[3]!=replay(cue=cue,fx=fx,baseline=True)[3],(cue,fx)
    assert replay()[0]!=replay(fx=True)[0]
    for bits in range(4):
        x=replay(fx=True,bootfx=bits)
        if bits==3:assert x==replay(fx=True)
    print('PASS MCU DMA to DSP callback; unpack, six channel isolation, pre-master SPORT, Cue, FX:',replay.cache_info().misses,'runs')
if __name__=='__main__':check()
