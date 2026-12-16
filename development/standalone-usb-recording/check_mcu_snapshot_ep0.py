"""Run the 48 kHz Korg ISR and snapshot endpoint side by side with the unmodified baseline."""
from hashlib import sha256
from struct import pack, unpack
from unittest import TestCase
from zlib import crc32

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0

from check_dma_capture import DMA_BANKS, ISR, ssi_words
from check_dsp_trace_transfer import fixture_message
from check_ep0 import CONFIGURED, request
from check_integrated import BOOT_PINS, DMA_CHANNEL_ENABLE, EP3_CSR, USB_SOF, USB_TX_DMA, USB_TX_FIFO
from check_master_gain_bridge import BASELINE_SHA
from check_recording import GAIN, HERE, MODE, OUTPUT, STATE, VSB_SHA, read
from check_return_mode_matrix import AudioLink
from check_usb_timing import prepare_capture
from firmware_layout import FLASH_CALLBACK
from mcu_snapshot import CONTEXT, OBSERVER, SCRATCH, SLOT, SnapshotReader, install_snapshot


def check(*, resident=False, transport=False):
    original=(HERE.parent/"official"/"KaossDJ_v0106.vsb").read_bytes()
    baseline=(HERE/"KaossDJ_1.06_Standalone_SSI0_48k_DIAGNOSTIC.vsb").read_bytes()
    assert sha256(original).hexdigest()==VSB_SHA and sha256(baseline).hexdigest()==BASELINE_SHA
    ref = prepare_capture(original[256:],baseline[256:],capture_48khz=True,initialize=transport)
    observer = OBSERVER
    link = None
    if resident or transport:
        from check_mcu_snapshot_layout import build_snapshot_layout
        candidate, (ep0,observer,_) = build_snapshot_layout(baseline, deferred=transport,
                                                               transport=transport)
        subject = prepare_capture(original[256:],candidate,capture_48khz=True,initialize=transport)
        if transport:
            link = AudioLink(candidate, pipe=subject)
        location = f"EP0 {ep0:#x}, callback {observer:#x}"
    else:
        subject = prepare_capture(original[256:],baseline[256:],capture_48khz=True)
        location = f"ep0/callback sizes {install_snapshot(subject)}"
    r=SnapshotReader(subject.transfer)
    c=subject.cpu
    c.mem_write(CONTEXT-4,b"HEAD")
    c.mem_write(SCRATCH+48,b"TAIL")
    completed=set()
    def dma(core,*_):
        core.reg_write(UC_ARM_REG_R0,0 if core.reg_read(UC_ARM_REG_R0) in completed else 3)
    for p in (ref,subject):
        cpu=p.cpu
        cpu.mem_write(0x01000054,pack("<I",0x01000600))
        cpu.mem_write(0x01000640,pack("<I",0x01000701))
        cpu.mem_write(0x01000700,b"\x70\x47")
        cpu.hook_add(UC_HOOK_CODE,dma,begin=0x01000700,end=0x01000700)

    expected={}
    expected_b_stream=bytearray()
    count=0
    def one_block():
        nonlocal count
        chan,rx2,rx0,tx0,tx2=DMA_BANKS[count%2]
        first_frame=4*count
        a,b=[],[]
        for i in range(first_frame,first_frame+4):
            a.extend((((i*85639+173*(ch+1)*(i+31))&0xffffff)-0x800000 for ch in (0,1)))
            b.extend((((i*89981+311*(ch+1)*(i+7))&0xffffff)-0x800000 for ch in (0,1)))
        completed.clear()
        completed.add(chan)
        gains=pack("<hh",(34+count*2757)%15000+10,(817+count*137)%13000+31)
        for p in (ref,subject):
            p.cpu.mem_write(GAIN+2,gains)
            p.cpu.mem_write(STATE+rx2,ssi_words(a))
            p.cpu.mem_write(STATE+rx0,ssi_words(b))
            p.service(ISR)
        for offset,n in ((tx0,32),(tx2,32),(OUTPUT-STATE,64)):
            assert read(c,STATE+offset,n)==read(ref.cpu,STATE+offset,n)
        words=unpack("<16i", read(ref.cpu,OUTPUT,64))
        raw=pack("<8i",*(v<<8 for v in a))
        gained=pack("<8i",*(w for j,w in enumerate(words) if j%4<2))
        expected[first_frame]=(raw,gained)
        expected_b_stream.extend(b"".join(v.to_bytes(3,"little",signed=True) for v in b))
        count+=1
        if count%12==0:
            packets=[]
            for p in (ref,subject):
                p.registers[EP3_CSR] &= ~1
                p.cpu.mem_write(DMA_CHANNEL_ENABLE,bytes(4))
                p.interrupt(bus_status=USB_SOF)
                source,dest,control=unpack("<III",read(p.cpu,USB_TX_DMA,12))
                n=((control>>4)&0x3ff)+1
                assert n==288 and dest==USB_TX_FIFO
                packets.append(read(p.cpu,source-n+1,n))
                p.service(0x8ac4)
            assert packets[0]==packets[1]==expected_b_stream[-288:]

    case=TestCase()
    def denied(fn,*args):
        with case.assertRaises(ValueError):
            fn(*args)
    def arm(session):
        reply = r.start(session)
        if transport:
            subject.service(0xb996)
        return reply
    # No host: no snapshot storage is written and both audio directions are unchanged.
    c.mem_write(CONTEXT,b"\xa5"*272)
    for _ in range(12):
        one_block()
    assert read(c,CONTEXT,272)==b"\xa5"*272
    sid=0x123
    start=request(0xc0,0xdc,sid,7,16)
    for addr,value in ((MODE,1),(BOOT_PINS,8),(CONFIGURED,0),(CONFIGURED,2)):
        old=read(c,addr,1)
        c.mem_write(addr,bytes([value]))
        assert subject.transfer(start) is None
        c.mem_write(addr,old)
    for q in (request(0x40,0xdc,sid,7,16),request(0xc1,0xdc,sid,7,16),
              request(0xc0,0xdc,0,7,16),request(0xc0,0xdc,16384,7,16),
              request(0xc0,0xdc,sid,7,17),request(0xc0,0xdc,sid,9,16)):
        assert subject.transfer(q) is None
    assert read(c,CONTEXT,272)==b"\xa5"*272
    for f in (r.status,r.blocks,r.close):
        denied(f,sid)
    assert arm(sid).committed==0
    denied(r.start,sid+1)
    for _ in range(18):
        one_block()
    assert r.start(sid).committed==1 and r.status(sid).frame==72
    for i in range(1,7):
        denied(r.part,sid,i)
    denied(r.close,sid+1)
    # The native callback publishes busy while executing. Supply this exact intermediate state.
    c.mem_write(CONTEXT+220,pack("<I",1))
    denied(r.close,sid)
    c.mem_write(CONTEXT+220,bytes(4))
    assert r.close(sid).committed==1
    assert read(c,SLOT,4)==pack("<I",FLASH_CALLBACK|1)
    for _ in range(6):
        one_block()
    sid+=1
    origin=count*4
    assert arm(sid).committed==0
    assert read(c,SLOT,4)==pack("<I",observer|1)
    for _ in range(60):
        one_block()
    assert r.status(sid).committed==3
    assert r.status(sid).frame==192
    snapshots=r.blocks(sid)
    for i,snap in enumerate(snapshots):
        frame=60+64*i
        assert snap.frame==frame
        raw,gained=expected[origin+frame]
        assert r.part(sid,2*i+1).payload==raw
        assert r.part(sid,2*i+2).payload==gained
    for i in (6,3,1,6):
        assert r.part(sid,i)==r.part(sid,i)
    denied(r.status,sid-1)
    original_reply=subject.transfer(request(0xc0,0xdc,sid,1,48))
    for pos in (0,4,6,7,8,12,27,43,44,47):
        bad=bytearray(original_reply); bad[pos]^=1
        denied(SnapshotReader(lambda _,v=bytes(bad):v).part,sid,1)
    forged=bytearray(original_reply)
    forged[4]^=1
    forged[-4:]=pack("<I",crc32(forged[:-4]))
    denied(SnapshotReader(lambda _: forged).part,sid,1)
    assert subject.transfer(request(0x81,10,index=1,length=1))==b"\1"
    if transport:
        trace_request = request(0xc0,0xd4,length=47)
        for fragment in range(2):
            wire = fixture_message(sid, 14*fragment, 28, bytes(range(14)))
            sent = 0
            # Twelve audio callbacks per millisecond. UART 31,250 baud, 8N1.
            for tick in range(1, len(wire)*384//100+2):
                one_block()
                due = min(len(wire), tick*100//384)
                if due > sent:
                    link.feed(wire[sent:due],2)
                    sent = due
            generation = fragment+1
            assert subject.transfer(trace_request) == pack("<II",generation,len(wire))+wire
            assert subject.transfer(request(0xc0,0xd5,generation,0,4)) == pack("<I",generation)
            assert subject.transfer(trace_request) == pack("<II",generation,0)
        print("Two maximum-length UART fragments and their USB acknowledgements interleaved with audio.")
    released=r.close(sid)
    assert released.committed==3
    denied(r.blocks,sid)
    before=read(c,CONTEXT,272)
    for _ in range(12):
        one_block()
    assert read(c,CONTEXT,272)==before and read(c,CONTEXT-4,4)==b"HEAD" and read(c,SCRATCH+48,4)==b"TAIL"
    print(f"Actual Thumb {location}. 6 parts, 3 raw+gained snapshots, CPU CRC32 and identity matched.")
    print(f"{count*4} stereo frames, {count//12} full 48 kHz USB packets, both SSI TX banks matched baseline throughout.")
    print("No host, early close, repeated/stale requests, busy close, corrupt CRC and cross-session replies tested.")


if __name__=="__main__":
    from argparse import ArgumentParser
    parser = ArgumentParser(description=__doc__)
    profiles = parser.add_mutually_exclusive_group()
    profiles.add_argument("--resident", action="store_true")
    profiles.add_argument("--transport", action="store_true")
    check(**vars(parser.parse_args()))
