"""Run a passive sampler and its automatic factory mode dispatch from original boot-record addresses."""
import argparse
import struct
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from check_dsp_master_runtime import SERIAL_BASE, source
from check_dsp_mix import (A, B, DUMP, DUMP_SHA, ENTRY, FX_IO, HALT, OBJECT, STACK,
                           call, constant, halfwords, initialize, make_elf, readout, run_elf)
from check_dsp_trace_observer import (HERE, OPTIONS, POINTER, SITE, assemble, direct_call,
                                      emit_bytes, load)
from check_dsp_trace_rx import DESCS, FRAMES, OFFSETS, SLOTS, store_word, vectors
from extract_dsp_region import extract_region
from inspect_spi_dump import blackfin_boot_candidate, factory_word_sum

BEGIN, END = 0xE9E79A, 0xE9E8C6
WRAPPER, PREPARE = 0xE9E7E8, 0xE9E860
MASTER_SITE, MASTER_ROUTINE = 0xE9EB6E, 0xE9E63E
MODE_TAIL = 0xE9EBFC
SUM = END - 2
MODE, ACTIVE = 0xFF803DB0, 0xFF803A1C
CTRL = 0xFF803ABC
SESSION, INPUT, COMMAND, TRIGGER = 0x500000, 0x520000, 0x480000, 0x510000
KNOB_CONTROL = TRIGGER + 0x1000
STREAM = 12 + FRAMES*32 + 4
ROWS, _ = vectors()


@dataclass(frozen=True)
class BackgroundFixture:
    sections: list
    callback: int
    report: tuple


def jump(source_address, target):
    delta = target-source_address
    assert delta % 2 == 0 and -4096 <= delta <= 4094
    return halfwords(0x2000 | ((delta//2) & 0xfff))


def trial_image(raw, asm, *, master_trace=False):
    assert sha256(raw).hexdigest() == DUMP_SHA
    source = (HERE/"dsp_trace_resident.S").read_text()
    code = asm((".set TRACE_MASTER,1\n" if master_trace else "") + source)
    assert len(code) == END-BEGIN
    assert code[0xE9E87E-BEGIN:0xE9E882-BEGIN] == direct_call(0xE9E87E,0xEA0FB0)
    site, routine = SITE, 0xE9E792
    if master_trace:
        site, routine = MASTER_SITE, MASTER_ROUTINE
        assert code[WRAPPER-BEGIN+4:WRAPPER-BEGIN+8] == direct_call(WRAPPER+4, routine)
    else:
        assert code[0xE9E804-BEGIN:PREPARE-BEGIN] == asm((HERE/"dsp_trace_rx.S").read_text())
    assert not any(code[POINTER-BEGIN:POINTER-BEGIN+32]) and code[-2:] == bytes(2)
    assert extract_region(raw,2,site,4) == direct_call(site,routine)
    assert extract_region(raw,2,MODE_TAIL,2) == bytes.fromhex("666c")
    trial = bytearray(raw)
    ranges = ((BEGIN, END), (site, site+4), (MODE_TAIL, MODE_TAIL+2))
    for (start,end), data in zip(ranges, (code, direct_call(site,WRAPPER), jump(MODE_TAIL, PREPARE))):
        serial = start + SERIAL_BASE
        assert 0x70000 <= serial < serial+len(data) <= 0x71000 and len(data) == end-start
        assert trial[serial:serial+len(data)] == extract_region(raw,2,start,len(data))
        trial[serial:serial+len(data)] = data
        assert extract_region(trial,2,start,len(data)) == data
    struct.pack_into("<H",trial,SUM+SERIAL_BASE,-factory_word_sum(trial) & 65535)
    assert factory_word_sum(raw) == factory_word_sum(trial) == 0
    assert blackfin_boot_candidate(raw,0) == blackfin_boot_candidate(trial,0)
    assert raw[:0x70000] == trial[:0x70000] and raw[0x71000:] == trial[0x71000:]
    print(f"Three fixed LOAD intervals, {sum(b-a for a,b in ranges)} bytes covered; "
          f"{sum(a!=b for a,b in zip(raw,trial))} bytes changed in the sector.")
    print("Sector SHA-256",sha256(trial[0x70000:0x71000]).hexdigest())
    return bytes(trial)


def receive_input(rows):
    incoming = bytearray()
    for block in range(len(rows)//4):
        bank = tuple((block + step) % 3 for step in (0,1,2,1))
        next_desc = [d + 16*((b+2)%3) for d,b in zip(DESCS,bank)]
        incoming += struct.pack("<4I",*next_desc)
        for port in range(2):
            incoming += struct.pack("<I",0xff800000 + OFFSETS[port] + 64*bank[port])
            for row in rows[4*block:4*block+4]:
                i = port*2
                incoming += struct.pack("<4I", row[4+i], row[i], row[5+i], row[i+1])
    return incoming


def control_message(status, value, controller=0x70):
    return (store_word(COMMAND+8, status | (controller<<8) | (value<<16))
            + constant(1,COMMAND) + call(0xE9DF02,0xFF803C10))


def master_rows(rows, audio, trigger_at):
    """Reference the original premix buffer and the actual outgoing SPORT words."""
    for n in range(FRAMES):
        block, frame = divmod(4*trigger_at+n, 4)
        offset = block*192
        left, _, right = struct.unpack_from("<3I", audio, offset+16*frame+4)
        pre = struct.unpack_from("<2I", audio, offset+128+8*frame)
        yield rows[block*4+frame][:4] + (left,right) + pre


def sessions(image, asm, sim, name, *, patched, prealloc=0, hold=False, switch=False, tremolo=False,
             rows=ROWS, report=False, trigger_at=2, trigger=(0xb6,126), background=None,
             loaded_regions=(), master_trace=False, master=127, knob_change=None):
    stock, extra = source(image)
    low, mixers, sections = initialize(stock,A,B,3,master,False,0x10000000 if tremolo else None)
    sections = {k:v for k,v in sections.items() if not 0xAD3A60 <= k < 0xB27150}
    sections.update(extra)
    for _, address, data in (*loaded_regions, *(background.sections if background is not None else ())):
        for base, region in sections.items():
            if base <= address and address+len(data) <= base+len(region):
                updated = bytearray(region)
                updated[address-base:address-base+len(data)] = data
                sections[base] = updated
                break
        else:
            sections[address] = data
    prog = bytearray(constant(14, STACK-64) + call(0xEA0858) + call(0x26BC,0xFF800000))
    for func in (0xAD517C,0xADEBDA,0xE9D880,0xFFA0BB62,0xFFA0BBD6,0xFFA0BED4,0xFFA0BD68):
        prog += call(func)
    prog += call(0xE9E394,OBJECT) + call(0xE9CECE,CTRL)
    prog += store_word(OBJECT+24,FX_IO) + store_word(CTRL+24,FX_IO) + mixers
    if prealloc:
        prog += constant(1,prealloc) + call(0xEA0FB0,3)
    prog += control_message(0xb6,63) + control_message(0xb5,127)
    prog += readout(((ACTIVE,4),(MODE,2)))
    if patched:
        prog += readout(((POINTER,4),))
    if not hold:
        prog += control_message(0xb6,64) + control_message(0xb6,127)
        if switch:
            prog += control_message(*trigger) + control_message(0xb6,0)
    prog += readout(((ACTIVE,4),(MODE,2)))
    if patched:
        prog += readout(((POINTER,4),))
    prog += call(SESSION) + halfwords(0x6000,HALT)
    low[:len(prog)] = prog
    # The session supplies packets and hardware DMA NEXT_DESC inputs; both the
    # message parser and the callback targets come from the second-stage image.
    fields = "\n".join(f'{load("P0",slot)} R0=[P3++]; [P0]=R0;' for slot in SLOTS)
    selected = load("P5",ACTIVE) + " P1=[P5]; R0=[P5]; P1=[P1+28]; P0=[P1+20]; R1=W[P1+16] (X); R0=R0+R1; CALL (P0);"
    out = ""
    for i in (2,3):
        out += load("P0",ACTIVE) + f"P0=[P0]; P0=[P0+{i*4}];" + emit_bytes("P0",64,f"tx{i}")
    out += load("P0",0xff900040) + emit_bytes("P0",64,"mix")
    expected_pointer = (0 if not patched or hold or prealloc>0x10000 else 0xE00130 if prealloc else 0xE00028)
    if not switch and (trigger is None or trigger != (0xb6,126)):
        expected_pointer = 0
    read_samples = (load("P0",POINTER) + emit_bytes("P0",4,"pointer")) if patched else ""
    if expected_pointer:
        read_samples += load("P0",POINTER) + 'P0=[P0];' + emit_bytes("P0",STREAM,"payload")
    background_call = ""
    if background is not None:
        address, length = background.report
        read_samples += load("P0",address) + emit_bytes("P0",length,"background_report")
        background_call = load("P0",background.callback) + " CALL(P0);"
    else:
        length = 0
    events = []
    if not hold and not switch and trigger is not None:
        events.append((trigger_at,TRIGGER,control_message(*trigger)))
    if knob_change is not None:
        frame, value = knob_change
        assert frame % 4 == 0 and 0 <= value <= 127
        events.append((frame//4,KNOB_CONTROL,control_message(0xb6,value,0x16)))
    schedule = ""
    sections_out = []
    for index, address, message in events:
        remaining = len(rows)//4-index
        assert 0 < remaining <= len(rows)//4
        schedule += f"""
R0={remaining} (Z); CC=R7==R0; IF !CC JUMP skip_{address:x};
{load("P0",address)} CALL(P0);
skip_{address:x}:
"""
        injection = asm(".text\n[--SP]=RETS;\n") + message + asm(".text\nRETS=[SP++]; RTS;\n")
        sections_out.append((f".control_{address:x}",address,injection))
    code = asm(f""".text
[--SP]=RETS;
{load("P3",INPUT)} {load("R7",len(rows)//4)}
next_block:
{schedule}
{fields}
.rept 2
P0=[P3++];
.rept 16
R0=[P3++]; [P0++]=R0;
.endr
.endr
{selected}
{out}
{background_call}
R7+=-1; CC=R7==0; IF !CC JUMP next_block;
{read_samples}
RETS=[SP++]; RTS;
""")
    elf = make_elf([(".main",ENTRY,low),(".input",INPUT,receive_input(rows)),(".session",SESSION,code)]
                   + sections_out
                   + [(f".b{k:x}",k,v) for k,v in sections.items()])
    audio_bytes = 192*(len(rows)//4)
    wanted = audio_bytes + 12 + (12 if patched else 0) + (STREAM if expected_pointer else 0) + length
    options = [o for o in OPTIONS if not o.startswith("--watch-cycles-break=")]
    options += [f"--watch-cycles-break={max(30000000,25000*len(rows)//4)}"]
    result = run_elf(sim,options,elf,wanted)
    if length:
        remote = result[-length:]
        result = result[:-length]
    step = 10 if patched else 6
    for i, (active,mode,ptr) in enumerate(((CTRL,0,0), (CTRL if hold or switch else OBJECT, 0 if hold or switch else 1,
                                                       expected_pointer if switch else 0))):
        state = result[i*step:(i+1)*step]
        assert state[:6] == struct.pack("<IBB",active,mode,1), (name,state)
        if patched:
            assert struct.unpack_from("<I",state,6)[0] == ptr, (name,state)
    audio = result[step*2:step*2+audio_bytes]
    if patched:
        assert struct.unpack_from("<I",result,step*2+audio_bytes)[0] == expected_pointer, name
    if expected_pointer:
        expected_rows = (master_rows(rows, audio, trigger_at) if master_trace else
                         rows[4*trigger_at:4*trigger_at+FRAMES])
        expected_payload = (bytes(32*FRAMES) if switch else
                            b"".join(struct.pack("<8I",*row) for row in expected_rows))
        expected = struct.pack("<3I",expected_pointer+12+int(master_trace),FRAMES,
                               0 if switch else FRAMES) + expected_payload
        assert result[-STREAM:-4] == expected, name
    if background is not None:
        assert report and expected_pointer
        return audio, result[-STREAM:], remote
    if report:
        assert expected_pointer
        return audio, result[-STREAM:]
    return audio


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("sim","assembler","objcopy"):
        p.add_argument("--"+name,required=True)
    args=p.parse_args()
    raw=DUMP.read_bytes()
    with TemporaryDirectory(prefix="kaoss-resident-") as tmp:
        def asm(src):
            return assemble(src,args.assembler,args.objcopy,Path(tmp))
        trial=trial_image(raw,asm)
        for name,options in (("standalone",{}),("tremolo",{"tremolo":True}),("controller",{"hold":True}),
                             ("boot only",{"trigger":None}),("stock resend",{"trigger":(0xb6,127)}),
                             ("wrong channel",{"trigger":(0xb5,126)}),
                             ("standalone then controller",{"switch":True}),("heap moved",{"prealloc":256}),
                             ("heap exhausted",{"prealloc":0x7d000})):
            stock=sessions(raw,asm,args.sim,name,patched=False,**options)
            result=sessions(trial,asm,args.sim,name,patched=True,**options)
            assert stock == result and len(set(stock)) > 64, name
            print(f"{name}: {len(stock)} stock mix and SPORT TX bytes equal.",flush=True)


if __name__=="__main__":
    main()
