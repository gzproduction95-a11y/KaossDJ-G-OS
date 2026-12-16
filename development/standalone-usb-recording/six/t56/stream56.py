"""Interleave real EP0 handler with simulated USB audio packets, using the packaged host module."""
from build56 import base,verify,HOME
from t5.storage.regression import inherited
from unittest.mock import patch
from runpy import run_path
import test_six,sys
from pathlib import Path
pyz=HOME.parents[2]/'modern-updater/studio-tests/product22/KAOSS DJ 刷机工具.app/Contents/Resources/Monitor.pyz'
assert pyz.is_file()
sys.path.insert(0,str(pyz))
Monitor=run_path(str(pyz),run_name='studio')['Monitor']
m=test_six.m
packet=m.playback_packet
def run(channels):
    counter=0
    def hooked(pipe,samples):
        nonlocal counter
        packet(pipe,samples)
        def get(page):
            return pipe.transfer(m.request(0xc0,0xe7,page,0x3400,40))
        if counter in (1,3,5):
            bridge=Monitor(get,HOME)
            assert bridge.direct
            before=get(2)[:8]
            n=counter+20
            bridge.command(dict(op='set',slot=13,fx=n))
            assert get(19)[17]==n and before==get(2)[:8]
        counter+=1
    with patch.object(m,'playback_packet',hooked):
        if channels==4:m.audio(3)
        else:
            test_six.transmit.cache_clear()
            assert test_six.transmit()==ref
    assert counter>=6
    print('PASS',channels,'outputs, 3 interleaved Apply commands, same audio data, session unchanged, packets',counter)
with base.isolated():
    b,c=base.candidate()
    verify(c)
    assert c.vsb==next((HOME/'staging').glob('*.vsb')).read_bytes()
    assert c.dsp==next((HOME/'staging').glob('*.bin')).read_bytes()
    with inherited(c):
        test_six.init()
        ref=test_six.transmit()
        run(4)
        run(6)
