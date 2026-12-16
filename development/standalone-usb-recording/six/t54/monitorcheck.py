from build54 import *
from t5.storage.regression import inherited
import sys
sys.path.insert(0,str(T53/'T5诊断.pyz'))
import reader
from struct import pack
from side import asm
from dsp_r9_layout import stream_offset
from raw_panel import PanelDesk,report,mask,A_KEYS,B_KEYS
reader.selftest()
with isolated():
 b,c=candidate()
 print(c.hashes)
 with inherited(c):
    import test_probe as tp
    m=tp.m
    for phase in [3,7]:
        img=bytearray(c.dsp)
        if phase==7:
            # Inject phase 7 at the input to the real reporting hook only.
            addr=0xe79200
            for a,inst in [(0xe7f258,direct_jump(0xe7f258,addr)),(addr,asm('.text\nR3=7; NOP;\n')+direct_jump(addr+4,0xe7a006))]:
                off=stream_offset(c.dsp,a,len(inst))
                img[off:off+len(inst)]=inst
        on,messages=tp.bench(bytes(img),True)
        s=m.session()
        seed=s.start();assert seed==1
        s.ack(seed,2);s.ack(seed,3)
        if phase==7:s.cpu.mem_write(m.CONTEXT+4,pack('<I',7))
        def get(k):return s.pipe.transfer(m.request(0xc0,0xe7,k,0x3400,40))
        def data():
            for msg in messages:
                s.link.feed(msg,2)
                assert m.word(s.cpu,m.CONTEXT+4)==phase
                yield get(2)
        reader.checked(get)
        packets=list(data())
        w=reader.collect(packets)
        assert len(w)==89 and reader.decode(w)['generation']==1
        import io,select,contextlib
        seq=iter(packets)
        now=[0.0]
        def waiting(*args):
            now[0]+=args[-1]+.00001
            return ([1] if now[0]>1.4 else [],[],[])
        def stream(k):return next(seq,packets[-1]) if k==2 else get(k)
        output=io.StringIO()
        with patch.object(select,'select',waiting),patch.object(reader,'monotonic',lambda:now[0]),patch.object(sys,'stdin',io.StringIO('\n')),contextlib.redirect_stdout(output):
            reader.watch(stream,None,False,True)
        assert 'DSP 快照 1' in output.getvalue() and 'Master_pre' in output.getvalue(),output.getvalue()
        print('PASS combined live desktop view phase',phase)
        print('PASS DSP report -> MCU -> USB -> host, phase',phase,'injected' if phase==7 else 'native')
    for n in [4,6]:
        d=PanelDesk(n);report(d)
        s=d.s
        reader.checked(get)
        print(reader.status(get))
        assert len(reader.cpu(get)['pages'])==33
        report(d,mask(A_KEYS,'Shift')|mask(B_KEYS,'Shift'))
        for i in range(14):
            for v in ([1,86] if i<8 else [1,86,0]):reader.assign(get,get,i,v)
        report(d)
        for k in [0x8056,0x8d01,0xffff]:assert get(k)==None
        print('PASS monitor and all 14 volatile assignments',n)
