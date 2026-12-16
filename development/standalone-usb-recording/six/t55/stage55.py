from build55 import base,T54,V54,PRIOR,verify,HOME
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
    assert c.hashes[:2]==('b99bbacdbce159edaa02d97db2255601f223f5d91f238e8f2a28645654cf5f27','bf480eeb3bef4ff36030cde45e18e42a65921da129774cc8e31f7953d0665cd9')
    v=root/'KaossDJ_1.06_DualDeck_T55.vsb'
    dsp=root/'DualDeck_T55_DSP.bin'
    rv=rb/'KaossDJ_1.06_T4_Return.vsb'
    rbin=rb/'DualDeck_T4_DSP.bin'
    for path,payload in ((v,c.vsb),(dsp,c.dsp),(rv,c.rollback_vsb),(rbin,base.spi.T4_BIN)):path.write_bytes(payload)
    base.pair.package(v,dsp,next(T54.glob('*.bin')),additional_priors=[next(base.T53.glob('*.bin'))])
    base.pair.package(rv,rbin,dsp)
    def inputs(folder):
        with ZipFile(next(folder.glob('*.installer.pyz'))) as z:return json.loads(z.read('release-inputs.json'))['from']
    assert all(sha256(x).hexdigest() in inputs(root) for x in (PRIOR,base.OLD))
    assert c.hashes[1] in inputs(rb)
    assert not stage.exists()
    root.rename(stage)
    print('PASS signed T5.5 pair from T5.3/T5.4 and T4 rollback',c.hashes)
