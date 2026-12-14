"""MCU companion to the DSP snapshot. Local simulator installation and host-side packet verification."""
from dataclasses import dataclass
from pathlib import Path
from struct import pack, unpack, unpack_from
from subprocess import run
from tempfile import TemporaryDirectory
from zlib import crc32

# Linked in additional pages in the CPU model only. No production flash claim.
HANDLER, OBSERVER = 0x15000, 0x15400
# 272 bytes within the unused host-playback sample array of the Standalone input-only profile.
CONTEXT, SCRATCH = 0x20002e00, 0x20002ee0
SLOT = 0x20001c24


def compiled_snapshot(*, next_setup, observer=OBSERVER,
                      context=CONTEXT, scratch=SCRATCH, original=0xff88, deferred=False,
                      trace_mailbox=None, dual_receive=False):
    from check_recording import HERE, assemble
    defs=(f"SNAPSHOT_CONTEXT={context:#x}", f"SNAPSHOT_SCRATCH={scratch:#x}",
          f"SNAPSHOT_ENTRY={observer & ~1:#x}", f"SNAPSHOT_ORIGINAL={original|1:#x}",
          f"SNAPSHOT_NEXT={next_setup|1:#x}")
    if deferred:
        defs += ("SNAPSHOT_DEFERRED",)
    if trace_mailbox is not None:
        defs += (f"TRACE_MAILBOX={trace_mailbox:#x}",)
    if dual_receive:
        defs += ("SNAPSHOT_DUAL_RX",)
    audio=assemble("mcu_snapshot_capture.S",defs)
    with TemporaryDirectory() as tmp:
        asm=Path(tmp)/"ep0.S"
        run(["clang","--target=armv7em-none-eabi","-mthumb","-mcpu=cortex-m4","-Oz",
             "-std=c11","-ffreestanding","-fno-builtin","-fno-jump-tables","-Wall","-Wextra","-Werror",
             *(f"-D{item}" for item in defs), "-S", HERE/"mcu_snapshot_ep0.c","-o",asm],check=True)
        ep0=assemble(asm)
    return ep0,audio


def install_snapshot(pipe, *, next_setup=0xea0c, original=0xff88):
    """Attach to an existing real 1.06 ControlPipe; chain the previous EP0 dispatcher."""
    from build_spi_diagnostic import SETUP_HOOK
    from check_recording import read
    from firmware_layout import thumb_branch
    cpu=pipe.cpu
    assert read(cpu,SETUP_HOOK,4)==thumb_branch(SETUP_HOOK,next_setup & ~1)
    ep0,audio=compiled_snapshot(next_setup=next_setup,original=original)
    assert len(ep0)<=OBSERVER-HANDLER and len(audio)<=0x1000-(OBSERVER-HANDLER)
    cpu.mem_map(HANDLER,0x1000)
    cpu.mem_write(HANDLER,ep0)
    cpu.mem_write(OBSERVER,audio)
    cpu.mem_write(SETUP_HOOK,thumb_branch(SETUP_HOOK,HANDLER))
    return len(ep0),len(audio)


@dataclass(frozen=True)
class SnapshotReply:
    committed: int
    frame: int
    payload: bytes


@dataclass(frozen=True)
class ReceiveBlock:
    frame: int
    lanes: tuple


class SnapshotReader:
    """Pass pipe.transfer (or a function taking the identical 8-byte setup packet)."""
    def __init__(self, control, *, dual_receive=False):
        self.control=control
        self.dual_receive=dual_receive

    def part(self, session, index):
        if not 1<=session<=16383 or not 0<=index<=8:
            raise ValueError("invalid snapshot session or request")
        size=48 if 1<=index<=6 else 16
        reply=self.control(pack("<BBHHH",0xc0,0xdc,session,index,size))
        if reply is None or len(reply)!=size:
            raise ValueError("snapshot not available")
        magic,sid,part,count,frame=unpack_from("<4sHBBI",reply)
        expected_magic = b"KMR1" if self.dual_receive else b"KMS1"
        if (magic,sid,part)!=(expected_magic,session,index) or count>3 or (
                size==48 and count!=3) or crc32(reply[:-4])!=unpack_from("<I",reply,size-4)[0]:
            raise ValueError("snapshot identity, completeness or checksum mismatch")
        return SnapshotReply(count,frame,bytes(reply[12:-4]))

    def start(self, session):
        return self.part(session,7)

    def status(self, session):
        return self.part(session,0)

    def close(self, session):
        return self.part(session,8)

    def _paired_blocks(self, session):
        if self.status(session).committed!=3:
            raise ValueError("snapshot still collecting")
        output=[]
        for i in range(3):
            raw=self.part(session,2*i+1)
            gained=self.part(session,2*i+2)
            if raw.frame!=60+64*i or gained.frame!=raw.frame:
                raise ValueError("snapshot halves or block positions disagree")
            def stereo(data):
                words=unpack("<8i",data)
                return tuple(tuple(w>>8 for w in words[ch::2]) for ch in (0,1))
            output.append((raw.frame,stereo(raw.payload),stereo(gained.payload)))
        return tuple(output)

    def blocks(self, session):
        from calibration_route import Block
        if self.dual_receive:
            raise ValueError("dual receive snapshots have no gained output")
        return tuple(Block(*parts) for parts in self._paired_blocks(session))

    def receive_blocks(self, session):
        if not self.dual_receive:
            raise ValueError("two receive pairs are not available in the calibration profile")
        return tuple(ReceiveBlock(frame, first+second) for frame,first,second in self._paired_blocks(session))
