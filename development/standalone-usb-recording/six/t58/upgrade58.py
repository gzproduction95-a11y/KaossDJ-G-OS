"""Simulated T5.3 / T5.4 -> candidate migration. Hardware IO is never used."""
from build54 import candidate,isolated,T53 as T5
from t5.storage import qualify,pair,spi
from hashlib import sha256
from build58 import T54,PRIOR,T57,BIN57,T56,BIN56,T55,BIN55,verify
def check(c,T5):
    old=next(T5.glob('*.bin')).read_bytes()
    v=next(T5.glob('*.vsb')).read_bytes()
    assert old in (BIN57,BIN56,BIN55,PRIOR) or sha256(old).hexdigest()=='f44c7f17ae0865ea9b29c76d415f6f51981c430fee3156783a0ac839ea9bc45c'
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
        print('PASS published',T5.name,' -> candidate, full equality and repeat zero changes')
    with qualify.profile(qualify.installer(),spi.T4_BIN,c.dsp):
        rollback=rp.OfflineSectorNOR(chip.data,duplex=True)
        assert rp.operate(rollback,c.rollback_vsb,spi.T4_BIN,c.dsp)>0
        assert rollback.data==spi.T4_BIN
        print('PASS return from candidate to exact T4')
if __name__=='__main__':
    with isolated():
        c=candidate()[1]
        verify(c)
        for version in (T57,T56,T55,T54,T5):check(c,version)
