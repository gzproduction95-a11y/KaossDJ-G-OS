"""Exercise the unmodified two-pass host reader on a modeled SPI image via native ARM EP0."""
from hashlib import sha256
from integrated import build6
from storage.check import profile,attach,OfflineSectorNOR,FACTORY,provision_sector,tc
from recovery_session import read_twice
from provision_mac import verify_unit
from universal_diagnostic import read_region
from provision_session import read_status,FAILED

def main():
    v,b,*_=build6()
    with profile(b) as rows:
        # Busy WIP after the first erase must abort with a finite timeout.
        stuck=OfflineSectorNOR(FACTORY,duplex=True,stuck_busy=True)
        control,poll=attach(stuck,v,b)
        with tc.assertRaisesRegex(RuntimeError,'错误码 3$'):
            provision_sector(control,0,b[rows[0]:rows[0]+4096],restore=False,wait=poll,duplex=True)
        state=read_status(control,duplex=True)
        assert state.phase==FAILED and state.error==3 and stuck.mutations==1
        assert control(0xc0,0xa1,0,0,60) is None
        print('PASS WIP timeout blocks SPI reads until restart')
        # Use the actual two-pass reader, without the faster model image shortcut.
        chip=OfflineSectorNOR(b,duplex=True)
        control,poll=attach(chip,v,b)
        verify_unit(control)
        assert read_region(control,'mcu-flash',0x5000,len(v)-256)==v[256:]
        progress=[]
        def report(round_no,n,total):
            progress.append((round_no,n,total))
            if n==total:
                print('PASS native pass',round_no,n,total)
        result=read_twice(control, report, progress_parts=32)
        assert result==b and chip.mutations==0 and progress[-1]==(2,len(b),len(b))
        print('PASS native ARM USB control, double whole NOR read',sha256(b).hexdigest(),len(progress),'progress reports')
if __name__=='__main__':main()
