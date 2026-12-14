"""Verify relocated DSP trace code and its heap reservation using the archived boot records."""
from argparse import ArgumentParser
from pathlib import Path
from struct import pack, pack_into, unpack_from
from tempfile import TemporaryDirectory

from check_dsp_master_runtime import SERIAL_BASE, source
from check_dsp_mix import DUMP, ENTRY, HALT, call, constant, halfwords, make_elf, readout, run_elf
from check_dsp_trace_layout import RECORD, ORIGINAL_DEST, header, loaded_ranges
from check_dsp_trace_observer import HERE, OPTIONS, assemble, direct_call, load
from check_dsp_trace_resident import BackgroundFixture, COMMAND, POINTER, ROWS, STREAM, SUM, sessions, trial_image
from check_dsp_trace_tx import SECTIONS, stock_queue_fixture
from dsp_trace_seal_fixture import native_seal, simulated_drain
from extract_dsp_region import extract_region
from inspect_spi_dump import BLACKFIN_FILL, BLACKFIN_HEADER, factory_word_sum
from recovery_resident_data import RESIDENT_SECTORS

SEAL, SENDER = 0xe7fd00, 0xe7fe00
STEP = SENDER + 408
HEAP_LENGTH = 0xe8242c
FINAL = 0x7fe04
SUM_WORD = 0x7fffe
FACTORY_HEAP = 0x7ffff
REDUCED_HEAP = SEAL - 0xe00000 - 1
INTERLEAVED_CONTEXT_SIZE = 40
REQUEST, REQUEST_STATE, REQUEST_CALL = 0xe7fc00, 0xe7fdc0, 0xe9df56
SEALED_WINDOW = (0x1c084,0x1cfe8)
SENDER_WINDOW = (0x1f014,0x1ffb0)
FACTORY_HEAP_WORD = 0x559e4


def build_layout(observer, asm):
    """Add two read-only code regions and reserve their addresses in Heap 3."""
    finalizer = asm((HERE/"dsp_trace_fixed_seal.S").read_text())
    sender = asm((HERE/"dsp_trace_tx.S").read_text())
    step = asm((HERE/"dsp_trace_background_step.S").read_text())
    assert len(step) <= 46 and len(sender) == STEP-SENDER and 0 < len(finalizer) <= 176
    assert step[12:16] == direct_call(STEP+12,SEAL)
    assert step[24:28] == direct_call(STEP+24,SENDER)
    transport = sender+step
    before, ranges = loaded_ranges(observer)
    assert before["end_exclusive"] == FINAL+16 and observer[FINAL+16:SUM_WORD+2] == b"\xff"*(SUM_WORD-FINAL-14)
    flags,dest,size,arg = BLACKFIN_HEADER.unpack_from(observer, RECORD)
    assert (flags&65535,dest,size,arg) == (1,ORIGINAL_DEST,212,0)
    original = observer[RECORD+16:RECORD+16+size]
    assert original[:208] == b"\xff"*208
    capacity = 16+size
    # The first two headers and their four original payload bytes precede
    # the finalizer record.
    packed = (header(1|BLACKFIN_FILL,dest,208,0xffffffff)+header(1,dest+208,4)+original[208:]
              +header(1,SEAL,176)+finalizer.ljust(176,b"\0"))
    assert len(packed) == capacity
    final = observer[FINAL:FINAL+16]
    tail = (header(1,SENDER,len(transport))+transport+header(1,HEAP_LENGTH,4)
            +pack("<I",REDUCED_HEAP)+final)
    assert FINAL+len(tail) < SUM_WORD and not (len(tail)&1)
    modified = bytearray(observer)
    modified[RECORD:RECORD+capacity] = packed
    modified[FINAL:FINAL+len(tail)] = tail
    modified[SUM_WORD:SUM_WORD+2] = bytes(2)
    pack_into("<H", modified, SUM_WORD, -factory_word_sum(modified)&65535)
    assert factory_word_sum(modified) == factory_word_sum(observer) == 0
    after, add = loaded_ranges(modified)
    assert after["entries"] == before["entries"] and after["end_exclusive"] == FINAL+len(tail)
    assert add == sorted(ranges+[(SEAL,SEAL+176),(SENDER,SENDER+len(transport))])
    assert extract_region(observer,2,HEAP_LENGTH,4) == pack("<I",FACTORY_HEAP)
    assert extract_region(modified,2,HEAP_LENGTH,4) == pack("<I",REDUCED_HEAP)
    for begin,end in ranges:
        expected = bytearray(extract_region(observer,2,begin,end-begin))
        if begin <= HEAP_LENGTH < end:
            pack_into("<I",expected,HEAP_LENGTH-begin,REDUCED_HEAP)
        assert extract_region(modified,2,begin,end-begin) == expected
    assert {i//4096*4096 for i,(a,b) in enumerate(zip(observer,modified)) if a!=b} == {0x74000,0x7f000}
    print(f"Sealer {len(finalizer)}/176 bytes at {SEAL:#x}; sender {len(sender)}; "
          f"foreground step {len(step)}; "
          f"{SUM_WORD-FINAL-len(tail)} bytes before the final archive checksum.")
    return bytes(modified), len(finalizer), len(transport)


def repack_records(image, start, end):
    """Merge adjacent initializations with identical destination bytes."""
    records = []
    cursor = start
    while cursor < end:
        flags,target,size,value = BLACKFIN_HEADER.unpack_from(image,cursor)
        kind = flags & 65535
        assert kind in (1,1|BLACKFIN_FILL) and size > 0 and size%4 == 0
        payload = cursor+16
        next_record = payload if kind&BLACKFIN_FILL else payload+size
        data = pack("<I",value)*(size//4) if kind&BLACKFIN_FILL else image[payload:next_record]
        records.append((target,data,image[cursor:next_record]))
        cursor = next_record
    assert cursor == end
    count = len(records)
    choices = [b""]*count
    costs = [0]*(count+1)
    following = [0]*count
    for i in range(count-1,-1,-1):
        target, _, original = records[i]
        choices[i], following[i], costs[i] = original,i+1,len(original)+costs[i+1]
        merged = bytearray()
        for j in range(i,count):
            address, data, _ = records[j]
            if address != target+len(merged):
                break
            merged.extend(data)
            cost = 16+len(merged)+costs[j+1]
            if cost < costs[i]:
                choices[i] = header(1,target,len(merged))+merged
                following[i], costs[i] = j+1,cost
    packed = bytearray()
    i = 0
    while i < count:
        packed.extend(choices[i])
        i = following[i]
    assert len(packed) == costs[0]
    return packed


def build_resident_layout(observer, asm, *, master_trace=False):
    """Install the full readback path without changing the DSP boot stream length."""
    flags = ".set TRACE_MASTER,1\n" if master_trace else ""
    finalizer = asm(flags + (HERE/"dsp_trace_fixed_seal.S").read_text())
    assert len(finalizer) <= 180
    seal_code = finalizer.ljust(180,b"\0")
    sender = asm((HERE/"dsp_trace_tx.S").read_text())
    step = asm((HERE/"dsp_trace_background_step.S").read_text())
    requested = "".join(f".set REQUEST_{name}_LO,{address&65535}\n.set REQUEST_{name}_HI,{address>>16}\n"
                        for name,address in (("STATE",REQUEST_STATE),("STEP",STEP)))
    decoder = asm(requested+(HERE/"dsp_trace_request.S").read_text())
    assert len(sender) == STEP-SENDER
    assert step[12:16] == direct_call(STEP+12,SEAL) and step[24:28] == direct_call(STEP+24,SENDER)
    modified = bytearray(observer)
    additions = []
    for (start,end), address, program, limit, prefix in (
        (SEALED_WINDOW,REQUEST,decoder,SEAL,(header(1,SEAL,len(seal_code))+seal_code,
                                            header(1|BLACKFIN_FILL,REQUEST_STATE,32))),
        (SENDER_WINDOW,SENDER,sender+step,0xe80000,()),
    ):
        records = repack_records(observer,start,end)+b"".join(prefix)
        room = end-start-len(records)-16
        assert len(program) <= room <= limit-address, (hex(address),len(program),room)
        code = program.ljust(room,b"\0")
        modified[start:end] = records+header(1,address,room)+code
        additions.append((address,code))
        print(f"Fixed stream window {start:#x}–{end:#x}: {len(program)} bytes loaded to {address:#x}.")
    assert SEAL+len(seal_code) <= REQUEST_STATE and REQUEST_STATE+32 <= SENDER
    assert observer[FACTORY_HEAP_WORD:FACTORY_HEAP_WORD+4] == pack("<I",FACTORY_HEAP)
    heap = pack("<I",REQUEST-0xe00000-1)
    modified[FACTORY_HEAP_WORD:FACTORY_HEAP_WORD+4] = heap
    original_call = direct_call(REQUEST_CALL,0xe9db74)
    route = direct_call(REQUEST_CALL,REQUEST)
    offset = REQUEST_CALL+SERIAL_BASE
    assert observer[offset:offset+4] == original_call
    modified[offset:offset+4] = route
    checksum_at = SUM+SERIAL_BASE
    modified[checksum_at:checksum_at+2] = bytes(2)
    checksum = pack("<H",-factory_word_sum(modified)&65535)
    modified[checksum_at:checksum_at+2] = checksum
    assert factory_word_sum(modified) == factory_word_sum(observer) == 0
    before, ranges = loaded_ranges(observer)
    after, new_ranges = loaded_ranges(modified)
    stage = before["entries"][1]["header_offset"]
    _, _, _, declared = BLACKFIN_HEADER.unpack_from(modified,stage)
    assert before["entries"] == after["entries"]
    assert before["end_exclusive"] == after["end_exclusive"] == stage+16+declared == FINAL+16
    assert modified[:4096] == observer[:4096] and modified[FINAL:] == observer[FINAL:]
    additions += [(SEAL,seal_code),(REQUEST_STATE,bytes(32))]
    assert new_ranges == sorted(ranges+[(a,a+len(data)) for a,data in additions])
    for address,data in additions:
        assert extract_region(modified,2,address,len(data)) == data
    for begin,end in ranges:
        expected = bytearray(extract_region(observer,2,begin,end-begin))
        for address,data in ((HEAP_LENGTH,heap),(REQUEST_CALL,route),(SUM,checksum)):
            if begin <= address < end:
                expected[address-begin:address+len(data)-begin] = data
        assert extract_region(modified,2,begin,end-begin) == expected
    stock = DUMP.read_bytes()
    assert {i//4096*4096 for i,(a,b) in enumerate(zip(stock,modified)) if a!=b} == set(RESIDENT_SECTORS)
    return bytes(modified),len(finalizer),len(sender+step)


def check_heap(sim, image, transport_size):
    regions, extra = source(image)
    regions = {k:v for k,v in regions.items() if not 0xAD3A60 <= k < 0xB27150}
    regions.update(extra)
    checks = 0x4a0000
    sizes = (18448, 0x10000, 0x60000, 0x8000, 0x1000, 0x100, 0x20, 0x10, 0x2800) + (8,)*12
    seal_bytes = extract_region(image,2,SEAL,176)
    sender_bytes = extract_region(image,2,SENDER,transport_size)
    program = bytearray(constant(14,0x30000)+call(0xEA0858))
    for i,size in enumerate(sizes):
        program += constant(1,size)+call(0xEA0FB0,3)
        program += constant(8,checks+4*i)+halfwords(0x9300)  # [P0] = R0
    program += readout(((checks,len(sizes)*4),(SEAL,len(seal_bytes)),(SENDER,len(sender_bytes))))
    program += halfwords(0x6000,HALT)
    sections = [(f".factory{a:x}",a,v) for a,v in regions.items()]
    elf = make_elf([(".main",ENTRY,program),(".reports",checks,bytes(len(sizes)*4)),
                    (".seal",SEAL,seal_bytes),(".sender",SENDER,sender_bytes)]+sections)
    result = run_elf(sim,OPTIONS,elf,len(sizes)*4+len(seal_bytes)+len(sender_bytes))
    assert result[len(sizes)*4:] == seal_bytes+sender_bytes
    allocations = unpack_from(f"<{len(sizes)}I",result)
    assert allocations[0] == 0xe00028 and any(allocations[1:]) and 0 in allocations, tuple(hex(a) for a in allocations)
    heap_end = 0xe00000+1+unpack_from("<I",extract_region(image,2,HEAP_LENGTH,4))[0]
    assert all(a == 0 or 0xe00000 <= a < a+n <= heap_end for a,n in zip(allocations,sizes))
    return allocations


def resident_regions(image, transport_size):
    layout = ((".sealer",SEAL,180),(".sender",SENDER,transport_size),
              (".receiver",REQUEST,252),(".request_state",REQUEST_STATE,32))
    return [(name,address,extract_region(image,2,address,size)) for name,address,size in layout]


def interleaved_fixture(image, asm, transport_size, wire_size, *, session=0x349):
    # Test scheduling and UART completion are explicit. CRC and queuing run
    # from addresses loaded by the candidate's boot records.
    assert 0 < session < 8192
    driver, wire = 0x510800,0x680000
    context = wire-INTERLEAVED_CONTEXT_SIZE
    def command(control, digit):
        return f"""{digit}
R0 <<= 16; {load("R1",0xb6|(control<<8))} R0=R0|R1;
{load("P0",COMMAND+8)} [P0]=R0;
{load("R1",COMMAND)} {load("R0",0xff803c10)} {load("P0",0xe9df02)} CALL(P0);
"""
    transfer = f"""R6=[P4+32]; R0=1318 (Z); CC=R6<R0 (IU); IF !CC JUMP done;
{command(0x72,"R0=127; R0=R0&R6;")}
{command(0x73,"R0=R6>>7;")}
{load("P0",0xe93834)} R0=B[P0] (Z); CC=R0==0; IF CC JUMP done;
R6+=1; [P4+32]=R6;
"""
    code = asm(f""".text
LINK 0;
[--SP]=(R7:4,P5:3);
SP+=-12;
{load("P4",context)}
R0=[P4+36]; CC=R0==0;
IF !CC JUMP have_buffer;
{load("P0",POINTER)}
R0=[P0]; CC=R0==0; IF CC JUMP done;
{load("R0",wire)} [P4+36]=R0;
/* Model the original UART task's initialized semaphore and empty FIFO
   after stock startup has cleared its working RAM. */
{load("P0",0xff803500)} {load("R0",0x691000)} [P0]=R0;
{load("P0",0x691000+0x17*8)} {load("R0",0x690000)} [P0]=R0;
{load("P0",0x690020)} R0=P0; [P0]=R0;
R0=1; [P0+16]=R0; [P0+20]=R0;
{load("P0",0xe93834)} R0=0; [P0]=R0; [P0+4]=R0; [P0+8]=R0; [P0+12]=R0;
{command(0x72,f"R0={session&127} (Z);")}
{command(0x73,f"R0={64+(session>>7)} (Z);")}
have_buffer:
{transfer}
{load("P0",0xffc00e44)}
P1=[P0]; R2=W[P0+12] (Z);
P3=[P4+36];
R3=R2;
copy:
R0=B[P1++] (Z); B[P3++]=R0;
R3+=-1; CC=R3==0; IF !CC JUMP copy;
[P4+36]=P3;
{load("P0",0xe93834)}
R0=[P0+4]; R0=R0+R2;
{load("R1",32767)} R0=R0&R1;
[P0+4]=R0;
R0=0; B[P0]=R0;
done:
SP+=12; (R7:4,P5:3)=[SP++]; UNLINK; RTS;
""")
    regions = stock_queue_fixture()
    regions += [(".context",context,bytes(INTERLEAVED_CONTEXT_SIZE)),
                (".driver",driver,code),(".received",wire,bytes(wire_size))]
    regions += resident_regions(image,transport_size)
    # Include DMA registers for the native sender; they are modeled memory.
    report = context, INTERLEAVED_CONTEXT_SIZE+wire_size
    return BackgroundFixture(regions,driver,report)


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ("sim","assembler","objcopy"):
        parser.add_argument("--"+name,required=True)
    parser.add_argument("--usb",action="store_true",help="pass the observed UART bytes through the native MCU USB model")
    args = parser.parse_args()
    stock = DUMP.read_bytes()
    with TemporaryDirectory(prefix="kaoss-dsp-layout-") as tmp:
        directory = Path(tmp)
        def asm(text):
            return assemble(text,args.assembler,args.objcopy,directory)
        observer = trial_image(stock,asm)
        image, seal_size, sender_size = build_resident_layout(observer,asm)
        check_heap(args.sim,image,sender_size)
        print("Factory heap initialization and allocations leave the transport addresses reserved.")
        dry = sessions(stock,asm,args.sim,"stock",patched=False,tremolo=True)
        patched, allocation = sessions(image,asm,args.sim,"background",patched=True,tremolo=True,report=True,
                                       loaded_regions=resident_regions(image,sender_size))
        assert dry == patched
        drain = simulated_drain(args.assembler,args.objcopy,directory)
        sections = [(f".factory{a:x}",a,extract_region(image,2,a,n)) for a,n in SECTIONS]
        sections.append((".sender",SENDER,extract_region(image,2,SENDER,sender_size)))
        finalizer = extract_region(image,2,SEAL,seal_size)
        sealed, wire = native_seal(args.sim,OPTIONS,sections,finalizer,SENDER,
                                   stock_queue_fixture(),drain,0x349,allocation,seal_address=SEAL,step=STEP)
        assert sealed[:-4] == allocation[:-4]
        print(f"Archived load records provided both routines: {len(sealed)} sealed bytes, {len(wire)} UART bytes.")
        rows = (ROWS*12)[:4*1700]
        fixture = interleaved_fixture(image,asm,sender_size,len(wire))
        normal = sessions(stock,asm,args.sim,"stock long playback",patched=False,tremolo=True,rows=rows)
        audio, retained, archive = sessions(image,asm,args.sim,"interleaved",patched=True,
                                             tremolo=True,rows=rows,report=True,background=fixture)
        captured = archive[INTERLEAVED_CONTEXT_SIZE:]
        results = unpack_from("<10I",archive)
        for label,reference,actual in (("audio",normal,audio),("retained",sealed,retained),("UART",wire,captured)):
            assert len(reference)==len(actual), (label,len(reference),len(actual))
            if reference != actual:
                offset = next(i for i,(x,y) in enumerate(zip(reference,actual)) if x!=y)
                raise AssertionError((label,offset,reference[offset:offset+16].hex(),
                                      actual[offset:offset+16].hex(),tuple(hex(v) for v in results)))
        print("1700 native audio callbacks on each side; all 326400 mixer and SPORT bytes matched during transmission.")
        if args.usb:
            from same_session_dsp import read_usb
            descriptor, samples = read_usb(captured)
            assert (descriptor,samples) == (retained[:12],retained[12:-4])
            print("DSP->UART->USB returned the complete capture while using the interleaved DSP execution.")


if __name__ == "__main__":
    main()
