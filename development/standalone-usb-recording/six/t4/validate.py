"""Run the inherited suites against the new in-memory pair without replacing prior logs."""
from integrated import *
import candidate,render,check as m,check_dsp_master_runtime as rt,check_duplex_dsp
from check_dsp_trace_layout import loaded_ranges
import runpy
from unittest.mock import patch
def scope():
    m.vsb,m.target,m.stage,m.boot,m.entries=build6()
    candidate.build6=build6
    candidate.beat.build=build6
    render.make_image=lambda:build6()[1]
    original=rt.source
    def relocated(raw):
        image,extra=original(raw)
        for a,b in loaded_ranges(raw)[1]:
            if 0xe78000<=a<0xe80000:extra[a]=extract_region(raw,2,a,b-a)
        return image,extra
    render.source=check_duplex_dsp.source=rt.source=relocated
    rt.BATCH=0x80000
    rt.INPUT=0x1000000
    rt.UART_INPUT=0x82000
    rt.UART_OBJECT=0x83000
    rt.PREPARE_HISTORY=0x81000
def main(k):
    scope()
    if k in ('mcu','beat','chain','stress','replay'):
        sys.argv=['regress.py',k]
        runpy.run_path(str(HERE.parent/'regress.py'),run_name='__main__')
    elif k=='snap':
        sys.modules['revision']=sys.modules[__name__]
        runpy.run_path(str(HERE.parent/'t33/test_snap.py'),run_name='__main__')
    elif k in ('reopen','final'):
        import release,os
        path=Path(os.environ['T4_STAGE'])
        v=next(path.glob('*.vsb'))
        b=next(path.glob('*.bin'))
        assert v.read_bytes()==m.vsb and b.read_bytes()==m.target
        with patch.multiple(release,build6=build6,FINAL=path,VSB=v.name,BIN=b.name):
            runpy.run_path(str(HERE.parent/('reopen.py' if k=='reopen' else 'final_check.py')),run_name='__main__')
    elif k=='extra':
        test=HERE.parent/'extra.py'
        runpy.run_path(str(test),run_name='__main__')
    elif k=='six':
        import test_six as t
        for mask in (3,2,1,0):
            sent=t.transmit(-1,mask)
            full=t.buses(t.render(sent,raw=m.target))
            assert all(any(x) for x in full)
            for ch in range(6):
                row=t.buses(t.render(t.transmit(ch,mask),raw=m.target))
                assert [i for i in (0,2,3) if row[i]!=full[i]]==([3] if ch>=4 else [0,2] if mask&(1<<(ch//2)) else []),ch
            print('PASS USB and SSI and isolation mask',mask)
    else:raise ValueError(k)
    print('PASS suite',k)
if __name__=='__main__':main(sys.argv[1])
