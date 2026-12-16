"""Full native IPL and maintenance acceptance tests. No hardware activity."""
from integrated import build6
from storage import service as s
from storage.check import (replay_pair, verify_ipl, profile, operate, IPL,
                           OfflineSectorNOR, HASH)
from storage.heap import heap
from storage.helper_check import check as check_helper


def qualify():
    v,b,stage,ipl,_=build6()
    assert ipl==IPL and len(stage)==4092 and stage==b[0x80000:0x80ffc]
    heap(b)
    check_helper(v,b)
    rollback=s.patch(s.T33,s.OLD,prior=b)
    assert s.sectors(s.OLD,b)==s.sectors(b)
    assert s.differences(s.FACTORY,s.T1).issubset(s.sectors(b))
    replay_pair(v,b,rollback)
    verify_ipl(s.T1_VSB,v)
    verify_ipl((s.ROOT/'official/KaossDJ_v0106.vsb').read_bytes(),v)
    with profile(b):
        chip=OfflineSectorNOR(s.T1,duplex=True)
        n=operate(chip,v,b)
        assert n==len(s.differences(s.T1,b))
        print('PASS T1 upgrade',n,'sectors, native readback')
    print('PASS T4 qualification; T1 + T3.3 + stock upgrade, both power-cut recoveries, T3.3 music rollback')
    print('QUALIFIED',HASH(v),HASH(b),HASH(rollback))


if __name__=='__main__':
    qualify()
