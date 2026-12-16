from build57 import base,T56,BIN56,T54,T55,PRIOR,BIN55,verify,HOME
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
    assert c.hashes[:2]==('38c66de42c2ccbd051b2e36c09ed90f8cd5c0438c4fa5c49319c940307e35c99','58f8b0bbf5a05d21a6c96d55c13913509c2a51c60e22bc4c7a86584a00d211d8')
    v=root/'KaossDJ_1.06_DualDeck_T57.vsb'
    dsp=root/'DualDeck_T57_DSP.bin'
    rv=rb/'KaossDJ_1.06_T4_Return.vsb'
    rbin=rb/'DualDeck_T4_DSP.bin'
    for path,payload in ((v,c.vsb),(dsp,c.dsp),(rv,c.rollback_vsb),(rbin,base.spi.T4_BIN)):path.write_bytes(payload)
    base.pair.package(v,dsp,next(T56.glob('*.bin')),additional_priors=[next(T55.glob('*.bin')),next(T54.glob('*.bin')),next(base.T53.glob('*.bin'))])
    base.pair.package(rv,rbin,dsp)
    def inputs(folder):
        with ZipFile(next(folder.glob('*.installer.pyz'))) as z:return json.loads(z.read('release-inputs.json'))['from']
    assert all(sha256(x).hexdigest() in inputs(root) for x in (BIN56,BIN55,PRIOR,base.OLD))
    assert c.hashes[1] in inputs(rb)
    assert not stage.exists()
    root.rename(stage)
    print('PASS signed T5.7 pair from T5.3/T5.4/T5.5/T5.6 and T4 rollback',c.hashes)
