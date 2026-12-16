from build56 import base,T54,T55,PRIOR,BIN55,verify,HOME
from tempfile import TemporaryDirectory
from pathlib import Path
from zipfile import ZipFile
import json
from hashlib import sha256
stage=HOME/'staging'
with base.isolated(),TemporaryDirectory(dir=HOME) as tmp:
    root=Path(tmp)/'pack'
    rb=root/'回退到T4'
    rb.mkdir(parents=True)
    b,c=base.candidate()
    verify(c)
    assert c.hashes[:2]==('dcb8b2b36a5d4cb3d35e8a3251e9061f670253f3f819f4ba41dd16d921e2537c','0312632b27f84c8375805258b844240203ac810097764ac6ecb82cde0dbcc417')
    v=root/'KaossDJ_1.06_DualDeck_T56.vsb'
    dsp=root/'DualDeck_T56_DSP.bin'
    rv=rb/'KaossDJ_1.06_T4_Return.vsb'
    rbin=rb/'DualDeck_T4_DSP.bin'
    for path,payload in ((v,c.vsb),(dsp,c.dsp),(rv,c.rollback_vsb),(rbin,base.spi.T4_BIN)):path.write_bytes(payload)
    base.pair.package(v,dsp,next(T55.glob('*.bin')),additional_priors=[next(T54.glob('*.bin')),next(base.T53.glob('*.bin'))])
    base.pair.package(rv,rbin,dsp)
    def inputs(folder):
        with ZipFile(next(folder.glob('*.installer.pyz'))) as z:return json.loads(z.read('release-inputs.json'))['from']
    assert all(sha256(x).hexdigest() in inputs(root) for x in (BIN55,PRIOR,base.OLD))
    assert c.hashes[1] in inputs(rb)
    assert not stage.exists()
    root.rename(stage)
    print('PASS signed T5.6 pair from T5.3/T5.4/T5.5 and T4 rollback',c.hashes)
