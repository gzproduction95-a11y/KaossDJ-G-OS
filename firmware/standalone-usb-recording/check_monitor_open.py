"""Use R3 normal USB control transfers on the CPU model. No physical device."""

from unittest import TestCase
from check_master_usb_session import Session,request
from check_master_resident_startup import STOCK,ROOT,AUTO_DELAY,linked_resident_stage,read_boot
from master_mac import checked,MONITOR_SHA,TARGET_SHA,TARGET
from monitor_open import DEST,CODE,INDEX,SIZES,capture


def main():
    vsb=checked(next(DEST.glob('*.vsb')),MONITOR_SHA)
    target=checked(ROOT/'固件交付/KDP8-R2'/TARGET,TARGET_SHA)
    boot=read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')
    s=Session(STOCK.read_bytes()[256:],vsb[256:],boot,linked_resident_stage(AUTO_DELAY)[0],delay=AUTO_DELAY,external_image=target)
    s.level(8192)
    s.stream(True)
    s.clock()
    s.clock()
    s.link.feed(bytes.fromhex('d8 0f'),2)
    for _ in range(8):
        s.clock(64)
    def read(n):
        return s.pipe.transfer(request(0xc0,CODE,n,INDEX,SIZES[n]))
    t=[0.]
    def wait(d):
        t[0]+=d
    with TestCase().assertRaises(TimeoutError):
        capture(read,0.015,lambda:t[0],wait)
    def advance(d):
        old=t[0]
        wait(d)
        if old<.01<=t[0]:
            s.stream(False)
            s.clock()
        if old<.025<=t[0]:
            s.stream(True)
            s.clock()
        for n in range(1,9):
            if old<.025+.016*n<=t[0]:
                s.clock(64)
        if old<.063<=t[0]:
            s.link.feed(bytes.fromhex('d8 0f'),2)
    t[0]=0
    result=capture(read,1,lambda:t[0],advance)
    assert result['code']=='timeout' and result['baseline']['reply_prefix']=='0xd80f'
    assert result['baseline']['opened']==1 and result['tail'][-1]['opened']==2
    assert {r['retries'] for r in result['rows']}==set(range(8))
    assert {r['seed'] for r in result['rows']}=={0,3}
    assert result['tail'][-1]['reply_prefix']=='0xd80f' and not any(r['header'] for r in result['rows'])
    print('R3 native EP0 observed real open counter, seed 3, seven retries and timeout with unrelated status bytes.')
    print('No physical device. Injected D8 0F only reproduces a suffix, not its origin.')


if __name__=='__main__':
    main()
