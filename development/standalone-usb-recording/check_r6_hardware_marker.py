"""Replay the R6 hardware trace with the installed Blackfin code and check stream framing."""
from argparse import ArgumentParser
from collections import deque
from hashlib import sha256
from json import loads
from pathlib import Path
from struct import pack, unpack_from, iter_unpack
from tempfile import TemporaryDirectory

from build_r6 import BIN, OUT, VSB, STOCK
from check_dsp_master_block_gate import session_frame, resident_image
from check_dsp_mix import ENTRY,HALT,SIM_OPTIONS,call,constant,halfwords,make_elf,readout
from check_dsp_master_runtime import DUMP, OPTIONS, fixture, run_elf, source
from check_dsp_trace_observer import assemble
from check_r4_factory_lanes import ADC, read_record
from extract_dsp_region import extract_region
from r6_install import SPI_SHA, APP_SHA
from check_master_resident_startup import AUTO_DELAY, linked_resident_stage, read_boot, ROOT
from check_master_usb_session import Session, POLL, dsp_reply, command
from check_master_resident_startup import CONTEXT, LOCAL_GUARD, STACK_BASE
from check_recording import assemble as thumb, read, INPUT
from check_return_mode_matrix import word
from r6_monitor import marker, report_dsp, unpack_reply, Trace

REPORT = OUT / '探针-20261214-024305-a4da64.json'
REPORT_SHA = 'efa451521c6fbe585c2f0f822efdf8f9bb20f645cffa62558fc3ab42b3ebd2ac'
REGIONS = ((0xe7f600,396),(0xe7f800,420),(0xe7fa00,452),(0xe7fc00,492),(0xe7fe00,464))


def read_trace():
    data = REPORT.read_bytes()
    assert sha256(data).hexdigest() == REPORT_SHA
    record = loads(data)
    assert record['dsp_complete'] and record['error'] is None
    trace = Trace()
    trace.seed = record['seed']
    trace.started = True
    trace.words = {int(k): v for k,v in record['dsp_words'].items()}
    assert trace.seed == trace.words[0] == 1
    decoded = report_dsp(trace)
    assert decoded == record['dsp']
    assert max(map(abs,decoded['pcm24']['A 原始输入'])) == 521758
    assert len(record['host']) == 16
    for sample in record['host']:
        state = sample['state']
        assert (state['phase'],state['seed'],state['usb_slots']) == (2,1,[0,0,0])
        for bank in range(2):
            sent = sample['ssi_pcm24'][f'SSI2 发缓冲 {bank}']
            assert marker(sent,trace.seed)['match']
    value = decoded['markers']['A 主控回传']
    assert value == dict(gain=8192,token=1<<24,expected=1,match=False,rotations=[3])
    print('Hardware trace: SSI2 sent token 1, SPORT0 saw 0x01000000 over one four-frame bank.')
    return tuple(decoded['pcm24']['A 主控回传'])


def native_replay(args, asm, observed):
    payload = (OUT/BIN).read_bytes()
    assert sha256(payload).hexdigest() == SPI_SHA
    code,extra = source(payload)
    extra.update({a:extract_region(payload,2,a,n) for a,n in REGIONS})
    stock = source(DUMP.read_bytes())
    rows,_ = read_record(ADC)
    commands = [(0,0xb6,0x70,127)] + [(1,*m) for m in session_frame(1,8192,65)]
    commands += [(i,0xb6,0x75,0x4d) for i in (26,36,52,68)]
    blocks,start,delay = 72,102,28

    def audio(override, resume_at=blocks):
        words = []
        for i in range(blocks):
            for port in range(2):
                for k in range(4):
                    t = start+4*i+k
                    analog = rows[t][:2] if port==0 else rows[t][2:4]
                    returned = rows[t-delay][2:4] if port==0 else rows[t-delay][:2]
                    if port==0 and 40<=i<resume_at and override is not None:
                        returned = tuple(s<<8 for s in override[2*k:2*k+2])
                    words.extend((returned[0],analog[0],returned[1],analog[1]))
        return pack(f'<{len(words)}i',*words)

    baseline = run_elf(args.sim,OPTIONS,fixture(*stock,None,asm,audio(None),delay,blocks,0,False,
                       configured=False,blocks=blocks),blocks*192)
    for label,samples,expected in [
        ('real DSP snapshot',observed,[2,2,2]),
        ('same frames aligned',observed[2:]+observed[:2],[2,3,3]),
    ]:
        elf = fixture(code,extra,None,asm,audio(samples),delay,blocks,0,False,configured=True,
                      installed=True,gate_commands=commands,blocks=blocks)
        out = run_elf(args.sim,OPTIONS,elf,blocks*192+400)
        count = unpack_from('<I',out,blocks*192+8)[0]
        fifo = out[blocks*192+16:blocks*192+16+count]
        phases = [unpack_reply(fifo[i+2:i+26])[0] for i in range(0,count,26)]
        assert phases==expected,(label,phases)
        if phases[-1]==3:
            for i in range(40,blocks):
                block=unpack_from('<48i',out,i*192)
                native=unpack_from('<48i',baseline,i*192)
                assert block[:32]==native[:32]
                assert block[32::2]==tuple(s&~255 for s in native[8:16])
        else:
            assert out[40*192:blocks*192]!=baseline[40*192:]
        print(label,phases)

    # Link both processors' existing paths with the new DSP framer in an
    # emulator-only section. No bootable or installable image is emitted.
    trial,sizes=resident_image(DUMP.read_bytes(),asm,rearm=True,autocal=True,
                               diagnostics=True,cross_return=True,probe=True,stream_marker_fixture=True)
    trial_code,trial_extra=source(trial)
    trial_extra.update({a:extract_region(trial,2,a,n) for a,n in sizes.items()})
    trial_extra[0x560000]=asm(Path(__file__).with_name('dsp_marker_framer.S').read_text())
    elf=fixture(trial_code,trial_extra,None,asm,audio(observed),delay,blocks,0,False,
                configured=True,installed=True,gate_commands=commands,blocks=blocks)
    out=run_elf(args.sim,OPTIONS,elf,blocks*192+400)
    count=unpack_from('<I',out,blocks*192+8)[0]
    fifo=out[blocks*192+16:blocks*192+16+count]
    assert [unpack_reply(fifo[i+2:i+26])[0] for i in range(0,count,26)]==[2,3,3]
    delta=0
    for i in range(41,blocks):
        block=unpack_from('<48i',out,i*192)
        native=unpack_from('<48i',baseline,i*192)
        assert block[32::2]==tuple(s&~255 for s in block[8:16])
        delta=max(delta,*(abs(a-b) for a,b in zip(block[8:16],native[8:16])))
    assert delta>0
    print('Native candidate routes actual Master after the shifted marker.')
    print('Transition leaves a measurable mix difference versus uninterrupted dry routing:',delta)


    # Exercise actual DSP rollback with the same rejected marker, then native dry audio.
    restore = [(0,0xb6,0x70,127)] + [(1,*m) for m in session_frame(1,8192,65)]
    restore += [(i,0xb6,0x75,0x4d) for i in (26,36,52,54,57,68)]
    restore += [(51,*m) for m in session_frame(1,8192,126)]
    restore += [(53,*m) for m in session_frame(1,8192,127)]
    restore.sort(key=lambda item:item[0])
    elf = fixture(code,extra,None,asm,audio(observed,resume_at=56),delay,blocks,0,False,
                  configured=True,installed=True,gate_commands=restore,blocks=blocks)
    out = run_elf(args.sim,OPTIONS,elf,blocks*192+400)
    count = unpack_from('<I',out,blocks*192+8)[0]
    fifo = out[blocks*192+16:blocks*192+16+count]
    phases = [unpack_reply(fifo[i+2:i+26])[0] for i in range(0,count,26)]
    assert phases==[2,10,26,26,32],phases

    # ARM foreground keeps asking in phase 2, with no time limit, until Live closes.
    app=(OUT/VSB).read_bytes()
    assert sha256(app).hexdigest()==APP_SHA
    boot=read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')
    stage,locations=linked_resident_stage(AUTO_DELAY)
    local=dict(delay=AUTO_DELAY,external_image=payload)
    def waiting():
        s=Session(STOCK.read_bytes()[256:],app[256:],boot,stage,**local)
        assert s.start()==1
        s.ack(1,2)
        assert all(s.clock(64)==POLL for _ in range(100))
        return s
    old=waiting()
    old.stream(False)
    assert old.clock(64)==command(1,6001,126)
    old.link.feed(dsp_reply(1,10),2)
    assert word(old.cpu,CONTEXT+4)==2
    print('R6 ARM rejects the matching stop ACK after phase 2; real DSP had confirmed 10, 26, and 32.')

    fixed=waiting()
    location=locations['master_session_rx.S']
    defs=(f'SESSION_CONTEXT={CONTEXT:#x}',)
    original=thumb('master_session_rx.S',defs)
    fix=thumb('master_session_rx.S',(*defs,'MASTER_ABORT_READY'))
    assert len(original)==len(fix)
    assert read(fixed.cpu,location,len(original))==original
    fixed.cpu.mem_write(location,fix)
    # Also check that a stop message cannot be accepted without a stop request.
    fixed.link.feed(dsp_reply(1,10),2)
    assert word(fixed.cpu,CONTEXT+4)==2
    fixed.stop(1,unplugged=False)
    print('Candidate ARM stop fix accepts phase 10 only with a pending stop; subsequent dry rollback completes.')

    # Same recovery with host still recording, starting from a fresh ready reply.
    auto=Session(STOCK.read_bytes()[256:],app[256:],boot,stage,**local)
    fg=locations['master_session_foreground.S']
    foreground=thumb('master_session_foreground.S',(
        *defs,'MASTER_ABORT_READY',f'MASTER_DELAY={AUTO_DELAY}',
        f'MASTER_LOCAL_GUARD={LOCAL_GUARD|1}',
        f"MASTER_SESSION_TX={locations['master_session_tx.S']|1}"))
    assert fg+len(foreground)<=STACK_BASE
    auto.cpu.mem_write(location,fix)
    auto.cpu.mem_write(fg,foreground)
    assert auto.start()==1
    auto.ack(1,2)
    for _ in range(7):
        assert auto.clock(64)==POLL
    assert auto.clock(64)==command(1,6001,126)
    auto.ack(1,10)
    auto.cpu.mem_write(INPUT,bytes(64))
    for _ in range(4):
        auto.pipe.service(LOCAL_GUARD)
    assert auto.clock(64)==command(1,6001,127)
    auto.ack(1,26)
    auto.ack(1,32)
    assert auto.clock(64)==b''
    assert word(auto.cpu,CONTEXT)==0
    assert all(auto.clock(64)==b'' for _ in range(8))
    print('Candidate ARM watchdog rolls back in 8 polls with host open and does not re-arm the same session.')




class Framer:
    """Reference for a future DSP decoder. Find the seed, then lock frame phase."""
    def __init__(self, seed):
        self.seed = seed
        self.tail = deque(maxlen=8)
        self.frame = -1
        self.phase = None
        self.last = None

    def push(self, left, right):
        self.frame += 1
        self.tail.extend((left,right))
        phase = self.frame % 4
        if self.phase is not None and phase != self.phase:
            return None
        parsed = marker(tuple(self.tail),self.seed)
        if parsed is None:
            return None
        token = parsed['token']
        if token in (0,0xffffffff):
            return None
        if self.last is None:
            if token != self.seed:
                return None
            self.phase = phase
        elif not 0 < token-self.last <= 64:
            return None
        self.last=token
        return token,parsed['gain']


def token_frames(token,gain):
    for digit in token.to_bytes(4,'big'):
        value=(digit<<16)|((gain&65535)^((digit<<8)|(digit^255)))
        yield gain,value-(1<<24) if value&(1<<23) else value


def check_framer(observed):
    # The repeated held seed from the hardware report must straddle the DMA boundary.
    ref=Framer(1)
    received=list(zip(observed[::2],observed[1::2]))
    assert [result for f in received*4 if (result:=ref.push(*f))]==[(1,8192)]
    assert ref.phase==0
    # Exercise all frame phases and gain changes across the receive bank boundary.
    for offset in range(4):
        ref=Framer(0x12fc)
        for _ in range(offset):
            assert ref.push(0,0) is None
        items=[(0x12fc,8192),(0x12fd,-32768),(0x12fe,0),(0x12ff,32767),(0x1300,3000)]
        expected=[]
        for t,g in items:
            expected.extend(v for frame in token_frames(t,g) if (v:=ref.push(*frame)))
        assert expected==items
        ignored=[(0x1300,4800),(0x1301+64,4800),(0xffffffff,8192)]
        assert not any(ref.push(*frame) for t,g in ignored for frame in token_frames(t,g))
        corrupt=list(token_frames(0x1301,8200))
        l,r=corrupt[2]
        corrupt[2]=(l,r^1)
        assert not any(ref.push(*f) for f in corrupt)
        assert [v for f in token_frames(0x1302,8200) if (v:=ref.push(*f))]==[(0x1302,8200)]
        assert ref.phase==(offset+3)%4
    print('Reference decoder: 4 frame phases, gain changes, token carry, corruption, replay and bounded gap passed.')


def check_native_framer(sim, asm, observed):
    code=asm(Path(__file__).with_name('dsp_marker_framer.S').read_text())
    decoder,context,source,returned=0x31000,0x32000,0x33000,0x34000

    def verify(frames,seed,expected):
        assert len(frames)%4==0
        pcm=b''.join(pack('<4i',left<<8,0,right<<8,0) for left,right in frames)
        body=constant(14,0x2f800)
        for offset in range(0,len(pcm),64):
            body+=constant(1,context)+call(decoder,source+offset)
            body+=constant(9,returned)+halfwords(0x9308)
            body+=readout(((returned,4),(context+20,4)))
        body+=readout(((context,28),))+halfwords(0x6000,HALT)
        elf=make_elf([('.entry',ENTRY,body),('.decoder',decoder,code),
                      ('.state',context,pack('<7I',0,0,0,0,0,0,seed)),
                      ('.samples',source,pcm),('.return',returned,bytes(4))])
        output=run_elf(sim,SIM_OPTIONS,elf,len(frames)*2+28)
        events=[(t,g) for t,g in iter_unpack('<Ii',output[:-28]) if t]
        assert events==expected,(events,expected)

    received=list(zip(observed[::2],observed[1::2]))
    verify(received*8,1,[(1,8192)])
    tokens=[(0x12fc,8192),(0x12fd,-32768),(0x12fe,0),(0x12ff,32767),(0x1300,3000)]
    for offset in range(4):
        values=[(0,0)]*offset
        values.extend(f for t,g in tokens for f in token_frames(t,g))
        values.extend(token_frames(0x1300,8192))
        values.extend(token_frames(0x1341,8192))
        damaged=list(token_frames(0x1301,-1))
        damaged[1]=(damaged[1][0],damaged[1][1]^1)
        values.extend(damaged)
        values.extend(token_frames(0x1302,-1))
        values.extend([(0,0)]*((-len(values))%4))
        verify(values,tokens[0][0],tokens+[(0x1302,-1)])
    print('Native Blackfin decoder:',len(code),'bytes; observed phase, all four alignments, changing gain and bad markers passed.')


if __name__=='__main__':
    parser=ArgumentParser()
    for name in ('sim','assembler','objcopy'):
        parser.add_argument('--'+name,required=True)
    args=parser.parse_args()
    trace=read_trace()
    with TemporaryDirectory() as tmp:
        native_replay(args,lambda s:assemble(s,args.assembler,args.objcopy,Path(tmp)),trace)
        check_native_framer(args.sim,lambda s:assemble(s,args.assembler,args.objcopy,Path(tmp)),trace)
    check_framer(trace)
