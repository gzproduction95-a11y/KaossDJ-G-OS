"""Replay existing recordings and supply actual pilot responses for silent Deck A."""
from build import *
from check_dsp_master_runtime import DUMP,source
from check_dsp_trace_layout import loaded_ranges
from extract_dsp_region import extract_region
from check_master_combined import wire_test,test_key_precedence,test_update_entry,test_mode_callers
from check_master_hardware_replay import read_record
from types import SimpleNamespace
from functools import partial
from unittest.mock import patch
import check_master_usb_session as usb
vsb,target,stage,ipl,entries=build()
print(sha256(vsb).hexdigest(),sha256(target).hexdigest())
stock=STOCK.read_bytes()[256:]
with TemporaryDirectory() as temp:
    start=base.service_layout(stock,ipl,base.GLUE+8,abort_ready=True,prepared=link(stock,Path(temp))[0])[2]
test_key_precedence(stock,vsb[256:],start)
test_update_entry(stock,vsb[256:])
test_mode_callers(stock,vsb[256:])
captures=tuple(read_record(path) for path in sorted((ROOT/'固件交付/通用诊断-一次安装测试').glob('Master-*.json')))
assert len(captures)==2
candidate=source(target)
for a,b in loaded_ranges(target)[1]:
    if 0xe7f100<=a<0xe80000:candidate[1][a]=extract_region(target,2,a,b-a)
with TemporaryDirectory() as temp,patch.object(usb,'Session',partial(usb.Session,configuration=four(stock))):
    def case(**kwargs):
        return wire_test(SimpleNamespace(sim=SIM,r9=True),lambda code:blackfin(code,ASM,OBJCOPY,Path(temp)),
            source(DUMP.read_bytes()),candidate,captures,(vsb,target,stage),**kwargs)
    b=case()
    assert b==case(gain=0)
    both=case(active=True)
    assert both!=b and both==case(active=True,master=0)
    assert case(active=True,a_only=True) not in (both,b)
    assert case(active=True,tremolo=False)!=both
    assert case(late_a=True)!=b
    print('PASS silent A, B only, zero gain, both, A only, FX bypass, master zero and A joining late')
