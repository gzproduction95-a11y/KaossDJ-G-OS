"""Simulated T5 -> candidate migration. Hardware IO is never used."""
from candidate51 import candidate,isolated,T5
from t5.storage import qualify,pair,spi
from hashlib import sha256
def check(c):
    old=next(T5.glob('*.bin')).read_bytes()
    v=next(T5.glob('*.vsb')).read_bytes()
    assert sha256(old).hexdigest()=='9388130cb4753ebf718cc90d496165a5c3f190152b72d4d2d8db3bd6be3f73ab'
    print('target',c.hashes)
    rp=qualify.replay
    rp.verify_ipl(v,c.vsb)
    pair.verify(c.vsb,c.dsp,old)
    with qualify.profile(qualify.installer(),c.dsp,old):
        chip=rp.OfflineSectorNOR(old,duplex=True)
        required=pair.service.differences(c.dsp,old)
        print('sector changes',len(required),[hex(a) for a in sorted(required)])
        assert rp.operate(chip,c.vsb,c.dsp,old)==len(required)
        assert set(qualify._erases(chip))==required
        assert chip.data==c.dsp
        n=chip.mutations
        assert rp.operate(chip,c.vsb,c.dsp,old)==0 and chip.mutations==n
        print('PASS published T5 -> candidate, full equality and repeat zero changes')
    with qualify.profile(qualify.installer(),spi.T4_BIN,c.dsp):
        rollback=rp.OfflineSectorNOR(chip.data,duplex=True)
        assert rp.operate(rollback,c.rollback_vsb,spi.T4_BIN,c.dsp)>0
        assert rollback.data==spi.T4_BIN
        print('PASS return from candidate to exact T4')
if __name__=='__main__':
    with isolated():check(candidate()[1])
