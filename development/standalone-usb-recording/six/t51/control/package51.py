"""Create a local T5.1 test pair from an already installed T5. Offline only."""
from candidate51 import T5,isolated,candidate
from t5.storage import pair,spi
from delivery import sha,files,run,APP,RB,RV,READER,CMD,BACK,SUM,ROOT as SRC
from tempfile import TemporaryDirectory
from shutil import copytree,copy2
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
from hashlib import sha256
import os,json,sys
HOME=Path(__file__).resolve().parents[1]
DEST=T5.parent/'DualDeck-T5.1'
STAGE=HOME/'staging'/DEST.name
ZIP=DEST.parent/(DEST.name+'.zip')
OLD=next(T5.glob('*.bin'))
V='KaossDJ_1.06_DualDeck_T51.vsb'
B='DualDeck_T51_DSP.bin'
HASH=('a0c4e71aa86c486636bcc5164542ce8104dc50bddc42927893d6c42733d52623',
      'e92136e990e5eca6c396df3686d66afc02ad85e96969d4109ccafcdacdad776c',
      'e00253cf46b8759a8d1c805d9b1af6f128c7b93657b03991708ecaae57139591')

def check(d,c):
    assert c.hashes==HASH and sha(OLD)=='9388130cb4753ebf718cc90d496165a5c3f190152b72d4d2d8db3bd6be3f73ab'
    for sub,v,b,prior,vsb,dsp in [(d,V,B,OLD,c.vsb,c.dsp),(d/BACK,RV,RB,d/B,c.rollback_vsb,spi.T4_BIN)]:
        assert (sub/v).read_bytes()==vsb and (sub/b).read_bytes()==dsp
        assert list(sub.glob('*.vsb'))==[sub/v] and list(sub.glob('*.bin'))==[sub/b]
        assert files(sub/APP)==files(T5/APP)
        run('codesign','--verify','--strict',sub/APP)
        pair.verify(vsb,dsp,prior.read_bytes())
        with ZipFile(sub/('.'+v+'.installer.pyz')) as z:
            assert z.testzip() is None and z.read('factory.spi')==pair.service.FACTORY
            cfg=json.loads(z.read('release-inputs.json'))
            assert cfg['vsb']==sha(sub/v) and cfg['bin']==sha(sub/b)
            assert cfg['from']==[sha(prior),sha(pair.service.DUMP)]
            assert z.read('__main__.py')==pair.helper_source((pair.service.UPDATER/'dsp_gui_install.py').read_bytes())
    assert (d/'原厂恢复/KaossDJ_v0106.vsb').read_bytes()==(pair.service.ROOT/'official/KaossDJ_v0106.vsb').read_bytes()
    assert os.access(d/CMD,os.X_OK)
    run('bash','-n',d/CMD)
    run('/usr/bin/python3','-IB',d/READER,'--self-test')
    with TemporaryDirectory() as tmp:
        cmd=Path(tmp)/'verify'
        run('xcrun','swiftc','-parse-as-library','-module-cache-path',Path(tmp)/'modules',
            *[pair.service.UPDATER/'source'/f for f in ('UpdateProtocol.swift','FirmwareFiles.swift','FlashPlan.swift','DSPInstall.swift')],
            SRC.parents[1]/'beat/VerifyPair.swift','-o',cmd)
        run(cmd,d,d/BACK)
    print('PASS Swift pairs, wrong BIN rejection, T5 -> T5.1 and T5.1 -> T4, reader and signatures')

def stage(c):
    assert not any(x.exists() for x in [STAGE,DEST,ZIP])
    STAGE.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=STAGE.parent) as tmp:
        d=Path(tmp)/STAGE.name
        r=d/BACK
        r.mkdir(parents=True)
        for p in [d,r]:copytree(T5/APP,p/APP,symlinks=True)
        copytree(T5/'原厂恢复',d/'原厂恢复')
        for f in ['BTT-LICENSE.txt',CMD,READER]:copy2(T5/f,d)
        for path,data in [(d/V,c.vsb),(d/B,c.dsp),(r/RV,c.rollback_vsb),(r/RB,spi.T4_BIN)]:
            path.write_bytes(data)
        pair.package(d/V,d/B,OLD)
        pair.package(r/RV,r/RB,d/B)
        check(d,c)
        d.rename(STAGE)
    print('PASS temporary T5.1 staging')

def publish(c):
    assert STAGE.is_dir() and not DEST.exists() and not ZIP.exists()
    logs=HOME/'proof'
    log=(logs/'accept.log').read_text()
    assert 'PASS candidate verification complete' in log and all(s in log for s in HASH)
    for name in ('panel','mcu','beat','stress','six','chain','replay','extra','snap','probe','btt','read','package'):
        assert 'PASS T5 suite '+name in log
    assert 'PASS six native series pairs' in (logs/'dsp51.log').read_text()
    assert 'PASS T5 suite recovery' in (logs/'arm51.log').read_text()
    with TemporaryDirectory(dir=STAGE.parent) as tmp:
        d=Path(tmp)/DEST.name
        copytree(STAGE,d,symlinks=True)
        for name in ['先看这里.md','验证记录.md']:copy2(HOME/name,d/name)
        copytree(T5.parent/'T5-实机检查/耳机与Master同步',d/'耳机与Master同步')
        archive=d/'离线记录'
        archive.mkdir()
        for name in ['accept.log','final-replay.log','stage.log','arm51.log','dsp51.log','protected.log','busy.log','rawT5.log','update51.log']:
            copy2(logs/name,archive/name)
        for part in ['delay/verify.log','delay/measurement.json','delay/armed_rca.json','delay/touched.json','delay/cutoffs.json',
                     'dspaudit/boot_integrated.log','dspaudit/work.log','dspaudit/regression.log']:
            copy2(HOME/part,archive/Path(part).name)
        entries=files(d)
        (d/SUM).write_text(''.join(f'{v}  {f}\n' for f,v in entries.items()))
        z=Path(tmp)/ZIP.name
        contents=files(d)
        with ZipFile(z,'x',compression=ZIP_DEFLATED,compresslevel=9) as arc:
            for p in contents:arc.write(d/p,str(Path(DEST.name)/p))
        with ZipFile(z) as arc:assert arc.testzip() is None and len(arc.namelist())==len(contents)
        run('ditto','-x','-k',z,Path(tmp)/'out')
        test=Path(tmp)/'out'/DEST.name
        assert files(test)==contents
        for p in contents:assert (test/p).stat().st_mode&0o111==(d/p).stat().st_mode&0o111
        check(test,c)
        assert files(test)==contents
        d.rename(DEST)
        z.rename(ZIP)
        print('PASS local files and zip',len(contents),sha(ZIP))
if __name__=='__main__':
    if not __debug__:raise RuntimeError('assertions required')
    with isolated():
        b,c=candidate()
        assert c.hashes==HASH
        {'stage':stage,'publish':publish}[sys.argv[1]](c)
