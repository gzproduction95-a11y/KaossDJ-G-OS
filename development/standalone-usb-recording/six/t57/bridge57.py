from build54 import *
from t5.storage.regression import inherited
from raw_panel import PanelDesk,report,mask,A_KEYS,B_KEYS
from t5.storage import qualify
from struct import pack
from side import asm
from dsp_r9_layout import stream_offset
import sys,json
from contextlib import redirect_stdout
from io import StringIO
src=Path(__file__).resolve().parents[3]/'modern-updater'
sys.path.insert(0,str(src/'source'))
sys.path.insert(0,str(src/'studio-tests/out/Studio.app/Contents/Resources/Monitor.pyz'))
import MonitorBridge as gui
from build57 import verify
from dataclasses import replace
from build55 import PRIOR,V54
def old_device():
    from build57 import V56,BIN56,V55,BIN55
    for v,old,ver in [(V56,BIN56,'T5.6'),(V55,BIN55,'T5.5')]:
        with inherited(replace(c,vsb=v,dsp=old)):
            d=PanelDesk(4);report(d)
            def get(k):return d.p.transfer(m.request(0xc0,0xe7,k,0x3400,40))
            bridge=gui.Monitor(get,tmp)
            assert bridge.version==ver and bridge.direct
            bridge.command(dict(op='set',slot=13,fx=86))
            try:bridge.command(dict(op='set',slot=14,fx=86))
            except ValueError:pass
            else:raise AssertionError
            assert get(19)[17]==86 and len(gui.core.panel(get(19))['slots'])==14
            print('PASS 14 slots and bounds',ver)
    with inherited(replace(c,vsb=V54,dsp=PRIOR)):
        d=PanelDesk(4);report(d)
        def get(k):return d.p.transfer(m.request(0xc0,0xe7,k,0x3400,40))
        bridge=gui.Monitor(get,tmp)
        assert not bridge.direct and get(0xa012)==None
        try:bridge.command(dict(op='set',slot=10,fx=6))
        except RuntimeError:pass
        else:raise AssertionError
        report(d,mask(A_KEYS,'Shift')|mask(B_KEYS,'Shift'))
        bridge.command(dict(op='set',slot=10,fx=6))
        assert get(19)[14]==6
        print('PASS legacy T5.4 guard and assignment')

from test_probe import bench,m
from check_spi_diagnostic import model_registers
def exercise():
    def get(k):
        return s.pipe.transfer(m.request(0xc0,0xe7,k,0x3400,40))
    for phase in (3,7):
        image=bytearray(c.dsp)
        if phase==7:
            addr=0xe79200
            for a,inst in [(0xe7f258,direct_jump(0xe7f258,addr)),(addr,asm('.text\nR3=7; NOP;\n')+direct_jump(addr+4,0xe7a006))]:
                i=stream_offset(c.dsp,a,len(inst))
                image[i:i+len(inst)]=inst
        _,messages=bench(bytes(image),True)
        s=m.session();token=s.start()
        s.ack(token,2);s.ack(token,3)
        if phase==7:s.cpu.mem_write(m.CONTEXT+4,pack('<I',phase))
        bridge=gui.Monitor(get,tmp)
        with redirect_stdout(StringIO()) as out:
            bridge.command(dict(op='follow',on=True))
            bridge.tick()
            bridge.command(dict(op='snap'))
            for msg in messages:
                s.link.feed(msg,2)
                if bridge.batch:bridge.fragment()
        events=[json.loads(x) for x in out.getvalue().splitlines()]
        assert any(x['kind']=='dsp' and x['levels'].keys()>={'Master_pre','headphones','to_MCU'} for x in events)
        raw=json.loads(Path(next(x['path'] for x in events if x['kind']=='saved')).read_text())
        assert raw['mcu']['phase']==phase and len(raw['dsp']['raw_words'])==89
        print('PASS GUI DSP and manual export during follow',phase)
    for n in (4,6):
        d=PanelDesk(n)
        report(d);s=d.s
        bridge=gui.Monitor(get,tmp)
        assert bridge.direct and bridge.version=='T5.7'
        def reject_busy():
            before=get(19)[4:20]
            assert get(0xa014) is None
            try:bridge.command(dict(op='set',slot=0,fx=20))
            except RuntimeError:pass
            else:raise AssertionError
            assert get(19)[4:20]==before
        assert all(get(k)==None for k in (0xa000,0xa700,0xb001,0xa057,0xffff,0x8805))
        d.touch(True);reject_busy();d.touch(False)
        report(d,wheels=(94,0));reject_busy();report(d)
        report(d,mask(B_KEYS,'Mode')|mask(A_KEYS,'Play'));reject_busy();report(d)
        d.clear()
        # MIDI-clock pulses alone cannot start the transport.
        d.midi(100,248);assert not get(4)[17]
        d.midi(111,250);assert get(4)[17]
        d.midi(121,252);assert not get(4)[17]
        d.midi(131,251);assert get(4)[17]
        d.midi(184,248);d.service(2300);assert not get(4)[17]
        print('PASS clock-only, Start, Stop, Continue, timeout',n)
        d.clear()
        with redirect_stdout(StringIO()) as out:
            for i in range(16):bridge.command(dict(op='set',slot=i,fx=12+i))
            bridge.command(dict(op='log',on=True));bridge.tick()
            bridge.command(dict(op='log',on=False))
        events=[json.loads(x) for x in out.getvalue().splitlines()]
        assert [x['fx'] for x in events if x['kind']=='assigned']==list(range(12,28))
        row=json.loads(Path(events[-2]['path']).read_text())
        assert row['slots']==list(range(12,28)) and 'pcm24' not in row
        assert row['storage']=='unsupported' and row['direct'] and row['assign_idle'] and not d.wire
        report(d,mask(A_KEYS,'Play'))
        assert get(19)[:2]==bytes([4,20]);reject_busy();report(d)
        report(d,wheels=(94,0));assert get(19)[:2]==bytes([2,12]);report(d)
        for j,keys in enumerate((A_KEYS,B_KEYS)):
            report(d,mask(keys,'Shift'))
            assert get(19)[:2]==bytes([10+j,26+j])
            assert gui.core.status(get)['owner']==['左 Shift','右 Shift'][j]
            assert len(gui.core.cpu(get)['panel']['slots'])==16
            reject_busy();report(d)
        for i in range(8,16):bridge.command(dict(op='set',slot=i,fx=0))
        assert get(19)[12:20]==bytes(8)
        # A touch arrives after the host checked the panel, before the device handles Apply.
        def racing(k):
            if k>=0xa000:d.touch(True)
            return get(k)
        race=gui.Monitor(racing,tmp)
        try:race.command(dict(op='set',slot=0,fx=20))
        except RuntimeError:pass
        else:raise AssertionError
        d.touch(False);assert get(19)[4]==12
        bridge.command(dict(op='set',slot=0,fx=20))
        assert get(19)[4]==20
        # A clean boot starts from built-in defaults.
        d=PanelDesk(n);report(d);s=d.s
        assert get(19)[4:20]==bytes([52,34,14,1,75,42,63,48]+[0]*8)
        print('PASS GUI 16 direct slots, 8 clears, active pad/jog/key, pending, race, relaunch, JSONL no PCM',n)
def recovery():
    rp=qualify.replay
    with qualify.profile(qualify.installer(),c.dsp,OLD):
        chip=rp.OfflineSectorNOR(c.dsp,duplex=True)
        fixture=rp.fixture
        def regs(*a,**k):
            pipe,control,poll=fixture(*a,**k)
            model_registers(pipe.cpu)
            return pipe,control,poll
        with patch.object(rp,'fixture',regs):control,_=rp.attach(chip,c.vsb,c.dsp,OLD)
        def read(kind,*args):
            assert kind==0xc0
            return control(kind,*args)
        with redirect_stdout(StringIO()) as out:
            gui.service(read,tmp,['info'])
            for key,a in [('mcu-flash','0x5000'),('spi','0x8b000'),('mcu-sram','0x20000000')]:
                gui.service(read,tmp,[key,a,'123'])
        assert len(list(tmp.glob('*.dat')))==3 and chip.mutations==0
        assert next(tmp.glob('*-spi.dat')).read_bytes()==c.dsp[0x8b000:0x8b07b]
        print('PASS MCU, SPI, SRAM, registers, zero NOR mutations')
with isolated(),TemporaryDirectory() as d:
    tmp=Path(d)
    b,c=candidate()
    print(c.hashes)
    verify(c)
    old_device()
    with inherited(c):exercise()
    recovery()
