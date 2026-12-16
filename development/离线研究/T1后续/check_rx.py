"""T1 Blackfin: actual interrupt byte stores and original queue drain vs raw drain.
Only ELF fixtures. No device IO. RTOS notifications and MIDI call replaced with observation.
"""
from inspect_bfin import ROOT, SIM, img, extract_region, TemporaryDirectory, Path, sha256, disasm
from envlab import HERE, ASM, OBJCOPY
from check_dsp_mix import make_elf, ENTRY, HALT, halfwords, run_elf
from check_dsp_trace_observer import assemble, OPTIONS, load
from aux_receive import receive
from aux_wire import match,dec
from struct import pack,unpack_from
from functools import lru_cache
import json

# MMIO, ISR start, stop before RTOS notifications, read cursor, ring, drain entry,
# compare FE, exit, parser object. All addresses from the shipped image.
PORTS=[
    (0xffc00400,0xffa05ffc,0xffa06036,0xe9381c,0xabf860,0xb0486c,0xb048a0,0xb048b8,0xe940ec),
    (0xffc02000,0xffa06044,0xffa0607e,0xe93814,0xabb860,0xb04802,0xb04836,0xb0484e,0xe940b4)]
START=0x3fc3
DATA=0x500000
RTS=halfwords(0x10)
@lru_cache(None)
def asm(s):
    with TemporaryDirectory() as folder:
        return assemble('.text\n'+s+'\n',ASM,OBJCOPY,Path(folder))
def native(a,b):
    return extract_region(img,2,a,b-a)

def trial(port,wire,raw):
    mmio,irq,end,cursor,ring,loop,cmp,exit_addr,obj=PORTS[port]
    assert 0<len(wire)<16384
    # Feed a synthetic register and run only the unmodified RX byte handling.
    # Deliberately wrap the 16 KiB ring. No interrupt/timing simulation.
    main=asm(f"""
        {load('SP',0x30000)}
        {load('P3',DATA)}
        {load('P2',mmio)}
        {load('R4',len(wire))}
        input_byte:
        R0=B[P3++] (Z); W[P2]=R0.L;
        {load('P1',irq)} CALL (P1);
        R4+=-1; CC=R4==0; IF !CC JUMP input_byte;
        {load('P1',loop)} CALL (P1);
        {load('P1',cursor)}
        .rept 8
        R0=B[P1++] (Z); OUTC R0;
        .endr
        R0=0;
    """)+halfwords(HALT)
    # For control case: leave the native skip in place. For raw case: extract
    # before the skip with a dedicated consumer. Never feed audio into MIDI.
    drain=native(loop,exit_addr)+asm("RETS=R5; RTS;")
    if not raw:
        # Save the return address normally preserved by the outer worker.
        entry=loop-2
        drain=asm("R5=RETS;")[:2]+drain
        assert len(drain)==2+exit_addr-loop+len(asm("RETS=R5; RTS;"))
        main=main.replace(asm(load('P1',loop)),asm(load('P1',entry)))
        loop=entry
    if raw:
        drain=asm(f"""
        {load('P5',cursor+4)} {load('P4',cursor)} {load('R6',ring)}
        raw_next:
        R0=[P5]; R1=[P4]; CC=R0==R1; IF CC JUMP raw_end;
        R0=R6+R1; P1=R0; R1+=1; R1<<=18; R1>>=18; [P4]=R1;
        R1=B[P1] (Z); OUTC R1; JUMP raw_next;
        raw_end: RTS;
        """)
    # Observe the exact byte at the original parser's call boundary.
    spy=asm(f"""{load('R2',obj)} CC=R2==R0; IF !CC JUMP bad; OUTC R1; RTS;
    bad: R1=0; OUTC R1; OUTC R1; RTS;""")
    pieces=[('.test',ENTRY,main),('.bytes',DATA,wire),('.isr',irq,native(irq,end)+RTS),
            ('.ring',ring,bytes(16384)),('.cursors',cursor,pack('<2I',START,START)),
            ('.drain',loop,drain),('.spy',0xb02e06,spy)]
    expected=wire if raw else wire.replace(b'\xfe',b'')
    out=run_elf(SIM,OPTIONS,make_elf(pieces),len(expected)+8)
    pos=(START+len(wire))%16384
    assert unpack_from('<2I',out,len(expected))==(pos,pos)
    assert out[:-8]==expected
    return out[:-8]

def check():
    vectors=json.loads((HERE/'mixed_vectors.json').read_text())
    blobs=[bytes.fromhex(b) for b in vectors.values()]
    assert len(blobs)==62 and all(len(b)==811 for b in blobs)
    stream=b''.join(b[576:] for b in blobs)
    print('T1 DSP SHA256',sha256(img).hexdigest())
    print('packets',len(blobs),'bytes',len(stream),'with FE',sum(254 in b[576:] for b in blobs),'FE bytes',stream.count(254))
    for port in range(2):
        control=trial(port,stream,False)
        raw=trial(port,stream,True)
        assert trial(port,bytes(range(256))*2,True)==bytes(range(256))*2
        assert trial(port,bytes(range(256))*2,False)==bytes(range(254))+b'\xff'+bytes(range(254))+b'\xff'
        broken=control.split(b'\0')[:-1]
        assert len(broken)==len(blobs)
        failed=0
        for i,b in enumerate(blobs):
            lane=b[:576]
            packet=raw[235*i:235*(i+1)]
            seq=unpack_from('<I',dec(packet[:-1]))[0]
            if match(seq,lane,broken[i]+b'\0') is None:failed+=1
            expected=match(seq,lane,packet)
            assert expected is not None
            data,cmd=expected
            assert sha256(pack('<I',seq)+data+cmd).hexdigest()==list(vectors)[i]
            if port==0:assert receive(seq,lane,packet)[0]==expected
        print('UART',port,'original parser input bytes',len(control),'failed records',failed,
              'raw bytes',len(raw),'intact records',len(blobs),'ring wrap & byte sweep PASS')
    print('PASS 62 Blackfin decoder replays with original input digests. UART timing/DMA not modeled.')
if __name__=='__main__':check()
