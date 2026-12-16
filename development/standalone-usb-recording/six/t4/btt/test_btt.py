"""Replay the deployed adapter with four simultaneous inputs, then ARM panel and return."""
import csv,struct,sys
from functools import lru_cache
from integrate import *
from check_dsp_mix import make_elf,ENTRY,HALT,run_elf
from check_duplex_dsp import OPTIONS
from envlab import SIM
from extract_dsp_region import extract_region
from inspect_spi_dump import factory_word_sum
from hashlib import sha256

def command(code):
    return f"R0={code} (X); {load('P0',BASE)} CALL(P0);"
def harness(cmds,blocks=48000,pre=None):
    a=''.join(command(x) for x in cmds)
    if pre:
        a=command(pre)+load('R6',250)+load('P4',BASE+0x60)+load('P0',0x91000)+load('P1',0x91100)+load('P2',0x91200)+("""
 P3=0; warm: CALL(P4); R6+=-1; CC=R6==0; IF !CC JUMP warm;
""")+command(0x56)+a
    return asm(f'''.text
 {load('SP',0x80000)}
 {a}
 {load('R7',blocks)}
 {load('P4',BASE+0x60)}
 {load('P0',0x91000)}
 {load('P1',0x91100)}
 {load('P2',0x91200)}
 {load('P5',0x100000)}
 R5=0; R2=SYSCFG; BITSET(R2,1); SYSCFG=R2;
next:
 R0=W[P5++] (X); R0<<=16;
 R1=W[P5++] (X); R1<<=16;
 R2=W[P5++] (X); R2<<=16;
 R3=W[P5++] (X); R3<<=16;
 .rept 4
 [P1++]=R3; [P1++]=R0; [P1++]=R3; [P1++]=R0;
 [P2++]=R2; [P2++]=R1; [P2++]=R2; [P2++]=R1;
 .endr
 P1+=-64; P2+=-64;
 R6=CYCLES;
 P3=0; CALL(P4);
 P3+=16; P1+=16; P2+=16; P0+=16; CALL(P4);
 P3+=16; P1+=16; P2+=16; P0+=16; CALL(P4);
 P3+=16; P1+=16; P2+=16; P0+=16; CALL(P4);
 R4=CYCLES; R4=R4-R6; R5=MAX(R4,R5);
 P1+=-48; P2+=-48; P0+=-48;
 R0=[P0]; R1=[P0+8];
 R0<<=20; R0>>=24; R1<<=20; R1>>=28; R0=R0|R1;
 OUTC R0;
 R7+=-1; CC=R7==0; IF !CC JUMP next;
 .rept 4
 OUTC R5; R5>>=8;
 .endr
 {load('P0',CTRL)}
 .rept 64
 R0=B[P0++] (Z); OUTC R0;
 .endr
 {load('P0',CTX+0xb80)}
 .rept 64
 R0=B[P0++] (Z); OUTC R0;
 .endr
 {load('P0',GATE)}
 R0=[P0]; OUTC R0;
 R0=0; .short {HALT}
''')

@lru_cache(None)
def inputs(indices):
    s=[None]*4
    with (REF/'build/samples.pcm').open('rb') as f:
        for k,i in enumerate(indices):
            f.seek(i*96000);s[k]=f.read(96000)
    v=bytearray(384000)
    for i,row in enumerate(s):
        v[2*i::8]=row[0::2];v[2*i+1::8]=row[1::2]
    return bytes(v)
LABELS=list(csv.DictReader((REF/'results.csv').read_text().splitlines()))
def run(code,cmds,tracks=(24,64,184,307),pre=None):
    regions=[('.text',ENTRY,harness(cmds,pre=pre)),('.btt',BASE,code),
            ('.gate',GATE,bytes(4)),('.ctx',CTX,b'\x55'*10112),('.pcm',0x100000,inputs(tracks))]
    elf=make_elf(regions)
    opts=[x for x in OPTIONS if not x.startswith('--watch-cycles-break')]+['--watch-cycles-break=150000000']
    raw=run_elf(SIM,opts,elf,48133)
    peak,*state=struct.unpack('<33IB',raw[48000:])
    echo=raw[:48000]
    assert state[-1]==0 and state[1]==770 and state[3]==46455, (peak,state)
    assert not any(echo[:35314]+echo[35346:47314]+echo[47346:]),echo[:10]
    def word(ix):
        frame=echo[ix:ix+32]
        if not any(frame):return 0
        a,b=struct.unpack('>HH',frame[:4])
        assert frame==frame[:4]*8 and b==a^0xa55a,(frame.hex(),state)
        return a
    results=(word(35314),word(47314))
    assert results[1]==state[7],(results,state)
    return echo,results,peak,state[20]
def standalone(code):
    for cmd in range(0x52,0x56):
        echo,v,peak,hint=run(code,[cmd],pre=0x55)
        row=LABELS[[24,64,184,307][cmd-0x52]]
        expect=(int(row['3cs']),int(row['4cs']) or int(row['3cs']))
        assert v==expect and hint==0,(cmd,v,expect,hint)
        print('PASS',hex(cmd),'3s/4s',v,'peak',peak,flush=True)
    for tap in (68,72):
        _,v,peak,hint=run(code,[0x49+tap//4,0x54])
        assert 6990<=v[0]<=7010 and 6990<=v[1]<=7010 and hint==tap*100,(tap,v,hint)
        print('PASS tap',tap,v,'peak',peak,flush=True)
    for ix in [308,309,310,311,312]:
        _,v,peak,hint=run(code,[0x52],(ix,64,24,184))
        assert v==(0,0),(ix,v)
        print('PASS control',ix,v,flush=True)
if __name__=='__main__':standalone(blob())
