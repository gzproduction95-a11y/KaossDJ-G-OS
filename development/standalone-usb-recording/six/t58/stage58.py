from build58 import base,T57,BIN57,T56,BIN56,T54,T55,PRIOR,BIN55,verify,HOME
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
    assert c.hashes[:2]==('e201b221e21bbdbfc710c4175020133aab53118ff5bdaad00463b10693bb6176', '27ad846b8b5cf89fba6e7b9799bfa9256429a3a9878b1c2867cbb60fc7819883')
    v=root/'KaossDJ_1.06_DualDeck_T58.vsb'
    dsp=root/'DualDeck_T58_DSP.bin'
    rv=rb/'KaossDJ_1.06_T4_Return.vsb'
    rbin=rb/'DualDeck_T4_DSP.bin'
    for path,payload in ((v,c.vsb),(dsp,c.dsp),(rv,c.rollback_vsb),(rbin,base.spi.T4_BIN)):path.write_bytes(payload)
    base.pair.package(v,dsp,next(T57.glob('*.bin')),additional_priors=[next(T56.glob('*.bin')),next(T55.glob('*.bin')),next(T54.glob('*.bin')),next(base.T53.glob('*.bin'))])
    base.pair.package(rv,rbin,dsp)
    def inputs(folder):
        with ZipFile(next(folder.glob('*.installer.pyz'))) as z:return json.loads(z.read('release-inputs.json'))['from']
    assert all(sha256(x).hexdigest() in inputs(root) for x in (BIN57,BIN56,BIN55,PRIOR,base.OLD))
    assert c.hashes[1] in inputs(rb)
    assert not stage.exists()
    root.rename(stage)
    print('PASS signed T5.8 pair from T5.3/T5.4/T5.5/T5.6/T5.7 and T4 rollback',c.hashes)
