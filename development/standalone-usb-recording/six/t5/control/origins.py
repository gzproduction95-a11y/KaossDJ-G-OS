"""Replay upgrades from older supported installed sets using the signed installer's source hashes."""
from delivery import STAGE,DEST,V,B,target,spi,pair,ZipFile,json
from t5.storage import qualify
from hashlib import sha256
from types import ModuleType
p=STAGE if STAGE.exists() else DEST
c=target()[1]
assert (p/V).read_bytes()==c.vsb and (p/B).read_bytes()==c.dsp
print('hashes',c.hashes)
with ZipFile(p/('.'+V+'.installer.pyz')) as z:
    cfg=json.loads(z.read('release-inputs.json'))
    module=ModuleType('t5_offline')
    exec(compile(z.read('__main__.py'),'signed_installer','exec'),module.__dict__)
s=pair.service
replay=qualify.replay
origins=[('T4',spi.T4_BIN),('T3.3',s.OLD),('T1',s.T1),('factory',s.FACTORY)]
assert {sha256(im).hexdigest() for _,im in origins}==set(cfg['from'])
with qualify.profile(module,c.dsp,spi.T4_BIN):
    for name,source in origins:
        chip=replay.OfflineSectorNOR(source,duplex=True)
        control,poll=replay.attach(chip,c.vsb,c.dsp,spi.T4_BIN)
        def reader(_,progress):
            for i in (1,2):progress(i,len(chip.data),len(chip.data))
            return bytes(chip.data)
        seen=[]
        n=module.install(control,c.vsb,c.dsp,s.FACTORY,cfg['from'],profile='duplex',restore=False,
              reader=reader,wait=poll,start_write=lambda:None,report=lambda f,label:seen.append((f,label)))
        assert chip.data==c.dsp and n==len(s.differences(source,c.dsp))
        assert seen[-1][0]==.99 and [f for f,_ in seen]==sorted(f for f,_ in seen)
        print('PASS signed installer',name,n,'sectors',len(seen),'progress events')
