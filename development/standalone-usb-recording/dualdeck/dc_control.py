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
def compare(vsb,target,stage,profile):
    captures=tuple(([(0,0,l<<8,r<<8,0,0,0,0)]*480,None) for l,r in ((620000,-410000),(-80000,120000)))
    candidate=source(target)
    for a,b in loaded_ranges(target)[1]:
        if 0xe7f100<=a<0xe80000:candidate[1][a]=extract_region(target,2,a,b-a)
    with TemporaryDirectory() as temp,patch.object(usb,'Session',partial(usb.Session,configuration=profile(stock))):
        try:
            wire_test(SimpleNamespace(sim=SIM,r9=True),lambda code:blackfin(code,ASM,OBJCOPY,Path(temp)),
                source(DUMP.read_bytes()),candidate,captures,(vsb,target,stage),active=True,gain=8192)
        except AssertionError as error:
            print('NEGATIVE',sha256(vsb).hexdigest()[:12],str(error))
            assert error.args==((59,'native mix, Master and SPORT0'),)
            return error.args
        raise AssertionError('Negative control changed')
prior_bin=next(PRIOR.glob('*.bin')).read_bytes()
previous=compare(next(PRIOR.glob('*.vsb')).read_bytes(),prior_bin,prior_bin[0x80000:0x80000+3440],duplex_configuration)
assert compare(vsb,target,stage,four)==previous
