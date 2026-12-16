"""Create a local T5.4 test pair from an already installed T5.3. Offline only."""
from build54 import T53 as T5,isolated,candidate
from t5.storage import pair,spi
from delivery import sha,files,run,APP,RB,RV,READER,CMD,BACK,SUM,ROOT as SRC
from tempfile import TemporaryDirectory
from shutil import copytree,copy2
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
from hashlib import sha256
import os,json,sys
HOME=Path(__file__).resolve().parent
DEST=T5.parent/'DualDeck-T5.4'
STAGE=HOME/'staging'/DEST.name
ZIP=DEST.parent/(DEST.name+'.zip')
OLD=next(T5.glob('*.bin'))
V='KaossDJ_1.06_DualDeck_T54.vsb'
B='DualDeck_T54_DSP.bin'
HASH=('559f5f4654ee4a363fda8bb67016e7c033af1cc823109e291998cb92e53fa995',
      '8ece01d0a81050192adad1581a5ff435f560c50982448ad18eead50d27825ff2',
      'e00253cf46b8759a8d1c805d9b1af6f128c7b93657b03991708ecaae57139591')

def check(d,c):
    assert c.hashes==HASH and sha(OLD)=='f44c7f17ae0865ea9b29c76d415f6f51981c430fee3156783a0ac839ea9bc45c'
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
    run('bash','-n',d/'实时监视与分配.command')
    assert (d/'实时监视与分配.command').read_bytes()==(HOME/'monitor.command').read_bytes()
    with ZipFile(d/READER) as z:assert z.read('__main__.py')==(HOME/'reader.py').read_bytes()
    run('/usr/bin/python3','-IB',d/READER,'--self-test')
    with TemporaryDirectory() as tmp:
        cmd=Path(tmp)/'verify'
        run('xcrun','swiftc','-parse-as-library','-module-cache-path',Path(tmp)/'modules',
            *[pair.service.UPDATER/'source'/f for f in ('UpdateProtocol.swift','FirmwareFiles.swift','FlashPlan.swift','DSPInstall.swift')],
            SRC.parents[1]/'beat/VerifyPair.swift','-o',cmd)
        run(cmd,d,d/BACK)
    print('PASS Swift pairs, wrong BIN rejection, T5.3 -> T5.4 and T5.4 -> T4, reader and signatures')

def stage(c):
    assert not any(x.exists() for x in [STAGE,DEST,ZIP])
    STAGE.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=STAGE.parent) as tmp:
        d=Path(tmp)/STAGE.name
        r=d/BACK
        r.mkdir(parents=True)
        for p in [d,r]:copytree(T5/APP,p/APP,symlinks=True)
        copytree(T5/'原厂恢复',d/'原厂恢复')
        for f in ['BTT-LICENSE.txt',CMD]:copy2(T5/f,d)
        copy2(HOME/'monitor.command',d/'实时监视与分配.command')
        with ZipFile(T5/READER) as orig, ZipFile(d/READER,'x',compression=ZIP_DEFLATED) as z:
            z.writestr('read_spi_diagnostic.py',orig.read('read_spi_diagnostic.py'))
            z.write(HOME/'reader.py','__main__.py')
        for path,data in [(d/V,c.vsb),(d/B,c.dsp),(r/RV,c.rollback_vsb),(r/RB,spi.T4_BIN)]:
            path.write_bytes(data)
        pair.package(d/V,d/B,OLD)
        pair.package(r/RV,r/RB,d/B)
        check(d,c)
        d.rename(STAGE)
    print('PASS temporary T5.4 staging')

def publish(c):
    assert STAGE.is_dir() and not DEST.exists() and not ZIP.exists()
    logs=HOME/'proof'
    required={
        'rapid':['PASS 50 consecutive selections with audio blocks','PASS rolling memory 83'],
        'master':['PASS two wheels and six assigned keys'],
        'long54':['PASS 9 extended PCM matches'],
        'maintenance':['PASS maintenance summary and read only MCU, SPI, SRAM'],
        'desk':['PASS key pad jog latest and fallback x50 4','PASS key pad jog latest and fallback x50 6'],
        'audio':['PASS DSP x50','PASS DSP 86/86'],
        'monitorcheck':['phase 3 native','phase 7 injected','PASS combined live desktop view phase 7','14 volatile assignments 6'],
        'render54':['PASS waveform change 52 42','PASS waveform change 1 42'],
        'phones':['PASS both cues off'],
        'oracle':['PASS 86/86 factory PCM matches'],
        'align':['lag fields preserved 24'],
        'pressure':['PASS pressure and recovery 4/6'],
        'baseline':['verified '+n for n in 'midi mcu beat stress six chain replay extra'.split()],
        'accept':['verified '+n for n in 'snap probe recovery read package'.split()],
        'btt':['verified btt','90.00 BPM latched BEFORE release'],
        'held':['PASS 26001 tempos','PASS 4 outs','PASS 6 outs','PASS no manual timeout flash','PASS T5.1 ordinary preset'],
        'upgrade':['PASS published T5.3','PASS return from candidate to exact T4']}
    for key,markers in required.items():
        log=(logs/(key+'.log')).read_text()
        assert all(t in log for t in (*markers,*HASH)) and 'Traceback' not in log,key
    assert 'PASS WAV timing' in (logs/'wav.log').read_text()
    assert 'PASS all matching' in (logs/'stock-delay.log').read_text()
    assert 'PASS temporary T5.4 staging' in (logs/'stage.log').read_text()
    with TemporaryDirectory(dir=STAGE.parent) as tmp:
        d=Path(tmp)/DEST.name
        copytree(STAGE,d,symlinks=True)
        for name in ['先看这里.md','验证记录.md']:copy2(HOME/name,d/name)
        copytree(T5.parent/'T5-实机检查/耳机与Master同步',d/'耳机与Master同步')
        archive=d/'离线记录'
        archive.mkdir()
        for name in (*required,'stock-delay','wav','stage'):
            copy2(logs/(name+'.log'),archive/(name+'.log'))
        for file in ('measurement','armed_rca','touched','cutoffs'):
            copy2(HOME.parent/'t51'/'delay'/(file+'.json'),archive/(file+'.json'))
        # Update the staged host module and recheck the reader in the extracted ZIP.
        with ZipFile(T5/READER) as orig, ZipFile(d/READER,'w',compression=ZIP_DEFLATED) as z:
            z.writestr('read_spi_diagnostic.py',orig.read('read_spi_diagnostic.py'))
            z.write(HOME/'reader.py','__main__.py')
        import maintenance
        maintenance.add(d)
        run('bash','-n',d/'维护只读/USb维护只读.command')
        run('/usr/bin/python3','-IB',d/'维护只读/USb读取器.pyz','--help')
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
