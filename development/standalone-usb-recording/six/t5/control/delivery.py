"""Release the exact T5 test pair and a T5-aware T4 rollback. Offline only."""
from verify import target
from t5.storage import pair, spi, regression
from pathlib import Path
from tempfile import TemporaryDirectory
from shutil import copytree, copy2
from hashlib import sha256
from zipfile import ZipFile, ZIP_DEFLATED
import subprocess, json, os, sys, re

ROOT=Path(__file__).resolve().parents[1]
PROOF=ROOT/'proof'
BASE=spi.T4_DIR
STAGE=ROOT/'staging'/'DualDeck-T5'
DEST=BASE.parent/STAGE.name
ZIP=DEST.with_suffix('.zip')
BACK='回退到T4'
APP='KAOSS DJ 刷机工具.app'
V='KaossDJ_1.06_DualDeck_T5.vsb'
B='DualDeck_T5_DSP.bin'
RV='KaossDJ_1.06_T4_Return.vsb'
RB='DualDeck_T4_DSP.bin'
CMD='读取T5状态.command'
READER='T5诊断.pyz'
DOCS=['先看这里.md','验证记录.md']
SUM='SHA256SUMS.txt'
HASH=('ec553330466f71f527249df0261fc1a0fbd4587bb134b32bf2348a00e7b1bb75',
      '9388130cb4753ebf718cc90d496165a5c3f190152b72d4d2d8db3bd6be3f73ab',
      'e00253cf46b8759a8d1c805d9b1af6f128c7b93657b03991708ecaae57139591')
def sha(path):return sha256(path.read_bytes()).hexdigest()
def files(path):
    return {f.relative_to(path):sha(f) for f in sorted(path.rglob('*')) if f.is_file() and f.name!='.DS_Store'}
def run(*a):subprocess.run(list(map(str,a)),check=True)
def bit_check(c):
    if not __debug__:raise ValueError('Run with assertions enabled')
    assert c.hashes==HASH
    assert len(pair.sectors(c.dsp))==43
    assert len(pair.service.differences(c.dsp,spi.T4_BIN))==17
    pair.verify(c.vsb,c.dsp)
    pair.verify(c.rollback_vsb,spi.T4_BIN,c.dsp)
    print('PASS pinned VSB, BIN, T4 return',*HASH)

def check(folder,c):
    assert (folder/V).read_bytes()==c.vsb and (folder/B).read_bytes()==c.dsp
    assert (folder/BACK/RV).read_bytes()==c.rollback_vsb and (folder/BACK/RB).read_bytes()==spi.T4_BIN
    assert (folder/'原厂恢复/KaossDJ_v0106.vsb').read_bytes()==(pair.service.ROOT/'official/KaossDJ_v0106.vsb').read_bytes()
    for d in [folder,folder/BACK]:
        assert files(d/APP)==files(BASE/APP)
        run('codesign','--verify','--strict',d/APP)
        assert any(os.access(f,os.X_OK) for f in (d/APP/'Contents/MacOS').iterdir())
        v,=d.glob('*.vsb')
        b,=d.glob('*.bin')
        for suf in ('installer.pyz','dsp.json','release.json'):
            assert (d/('.'+v.name+'.'+suf)).is_file()
        with ZipFile(d/('.'+v.name+'.installer.pyz')) as z:
            assert z.testzip() is None
            cfg=json.loads(z.read('release-inputs.json'))
            assert cfg['vsb']==sha(v) and cfg['bin']==sha(b)
            assert cfg['from'][0]==sha(folder/BACK/RB if d==folder else folder/B)
            assert z.read('factory.spi')==pair.service.FACTORY
            assert z.read('__main__.py')==pair.helper_source((pair.service.UPDATER/'dsp_gui_install.py').read_bytes())
    assert os.access(folder/CMD,os.X_OK)
    run('bash','-n',folder/CMD)
    run('/usr/bin/python3','-IB',folder/READER,'--self-test')
    with TemporaryDirectory() as tmp:
        cmd=Path(tmp)/'verify'
        run('xcrun','swiftc','-parse-as-library','-module-cache-path',Path(tmp)/'modules',
            *[pair.service.UPDATER/'source'/f for f in ('UpdateProtocol.swift','FirmwareFiles.swift','FlashPlan.swift','DSPInstall.swift')],
            ROOT.parents[1]/'beat/VerifyPair.swift','-o',cmd)
        run(cmd,folder,folder/BACK)
    print('PASS app, signatures and reader')

def reader(folder):
    src=(ROOT.parent/'t4/t4_reader.py').read_text().replace('T4','T5').replace("b'KDT5'","b'KDT4'")
    assert "SIGNATURE=b'KDT4'" in src
    src=src.replace('没有读到 T5 诊断标识','没有读到兼容的 T4 诊断标识').replace("dual_active=bool(w[68])","legacy_52_75_active=bool(w[68])")
    src=src.replace("print('同一组样本中", "print('双效果状态字段只对应旧版 52→75。新转盘和快捷键串联请看 Master 和回录。')\n        print('同一组样本中")
    with ZipFile(folder/READER,'x',compression=ZIP_DEFLATED) as z:
        z.writestr('__main__.py',src.encode())
        z.write(ROOT.parents[1]/'read_spi_diagnostic.py','read_spi_diagnostic.py')
    (folder/CMD).write_text((ROOT.parent/'t4/read.command').read_text().replace('T4','T5'))
    (folder/CMD).chmod(0o755)

def stage(c):
    assert not any(x.exists() for x in [STAGE,DEST,ZIP])
    STAGE.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=STAGE.parent) as tmp:
        d=Path(tmp)/STAGE.name
        r=d/BACK
        r.mkdir(parents=True)
        for p in [d,r]:copytree(BASE/APP,p/APP,symlinks=True)
        copytree(BASE/'原厂恢复',d/'原厂恢复')
        copy2(BASE/'BTT-LICENSE.txt',d)
        for path,data in [(d/V,c.vsb),(d/B,c.dsp),(r/RV,c.rollback_vsb),(r/RB,spi.T4_BIN)]:
            path.write_bytes(data)
        pair.package(d/V,d/B,r/RB)
        pair.package(r/RV,r/RB,d/B)
        reader(d)
        check(d,c)
        d.rename(STAGE)
    print('PASS staged T5 and compatible T4 return')

def gate():
    tests='regression panel unique duplicate_audio native repeat extended matrix history rolling joint queue heavy reverse rank legacy dynamic signing origins sessions'.split()
    logs={name:(PROOF/(name+'.log')).read_text() for name in tests}
    for name,log in logs.items():
        assert not any(x in log for x in ['Traceback','FAIL ','AssertionError','difference ',' error ']),name
        if name!='queue':assert all(h in log for h in HASH),name
    for name in regression.SUITES:assert 'PASS T5 suite '+name in logs['panel' if name=='panel' else 'regression'],name
    assert logs['panel'].count('distinct FX')==2
    assert 'PASS 86/86 duplicate' in logs['unique'] and 'PASS native HOLD' in logs['unique']
    for name,k in [('T4',17),('T3.3',39),('T1',40),('factory',43)]:
        assert f'PASS signed installer {name} {k} sectors' in logs['origins']
    for check in ['PASS 12 sessions','skipped SOF 5','PASS six reopen x8','PASS suite final','PASS suite reopen']:
        assert check in logs['sessions']
    assert 'PASS distinct pair screening' in logs['rank']
    for num,frames in [(1,512),(34,512),(79,16384)]:
        assert f'PASS duplicate kept single factory audio {num} {frames} ' in logs['duplicate_audio']
    assert 'Actual hardware waits excluded' in logs['duplicate_audio']
    assert {(int(a),int(b)) for a,b in re.findall(r'^(\d+) (\d+) \d+ \d+$', logs['rank'], re.M)[:2]}=={(33,79),(79,33)}
    score=re.findall(r'^(\d+) (\d+) (\d+) (\d+)$',logs['rank'],re.M)
    assert len({(a,b) for a,b,_,_ in score if a!=b})==len(score)==7310
    assert 'PASS inherited ELF carries 10 extension regions and 9 DSP edits' in logs['regression']
    for marker in ['PASS native T5 → T4 rollback','PASS native T4 → T5','PASS SPI interruption 360','PASS SPI interruption 2','PASS native SPI double-read']:
        assert marker in logs['regression'],marker
    for name in ['matrix','history']:
        rows=[tuple(map(int,m)) for m in re.findall(r'^(\d+) (\d+) match ([01]) ',logs[name],re.M)]
        assert [(a,b) for a,b,k in rows]==[(i,j) for i in range(1,87) for j in range(1,87) if i!=j],name
        print(name,len(rows),sum(k for a,b,k in rows),'with signal')
        assert sum(k for a,b,k in rows)==(6491 if name=='matrix' else 7310)
    voiced=set()
    for name,n,count in [('native',86,512),('repeat',86,512),('extended',11,32768)]:
        runs=re.findall(r'^(\d+) MATCH '+str(count)+r' (signal|zero) ',logs[name],re.M)
        assert len({int(i) for i,_ in runs})==len(runs)==n
        voiced.update(int(i) for i,s in runs if s=='signal')
    for n in [66,77,80,83]:
        assert all(f'({n}, {v},' in logs['rolling'] for v in (True,False))
        voiced.add(n)
    assert voiced==set(range(1,87))
    assert 'capture passed, wrap and L/R' in logs['rolling']
    assert logs['joint'].count('PASS native UART')==16
    for name,a,b in [('heavy',79,33),('reverse',33,79)]:
        match=re.search(f'PASS native UART {a} {b} 3 32768 '+r'(\d+) ',logs[name])
        assert match and int(match.group(1))>0
        cost=int(re.search(r'cycles/pair\): (\d+) cycles',logs[name]).group(1))
        assert 0<cost<43008 and str(cost) in (ROOT/'验证记录.md').read_text(),(name,cost)
    # Both entry methods must produce the same master signal with identical controls.
    for n in ('4','6'):
        pattern=r'52→75 frames 672 route 3 USB '+n+r' Cue 3 Master 127 mute -1 BTT 0 peak [0-9]+ compare True PCM ([0-9a-f]+)'
        assert re.search(pattern,logs['legacy'])[1]==re.search(pattern,logs['dynamic'])[1]

    assert logs['queue'].count('PASS ')==6 and '87 and 120 rejected' in logs['queue']
    for mode in ['dynamic','legacy']:
        assert 'PASS T5 via '+mode+' 52 and 75' in logs[mode]
    assert logs['signing'].count('wrong BIN rejection')==2 and 'PASS staged' in logs['signing']
    print('PASS 86 individual, 7310 ordered distinct pairs, 14 inherited suites, joint, timing, panel and both packages')
    return tests

def sums(folder):
    c=subprocess.run(['shasum','-a','256','-c',SUM],cwd=folder,capture_output=True,check=True)
    assert len(c.stdout.splitlines())==len(files(folder))-1
    print('PASS checksums',len(c.stdout.splitlines()))
def publish(c):
    assert not DEST.exists() and not ZIP.exists()
    tests=gate()
    for doc in DOCS:copy2(ROOT/doc,STAGE)
    assert all(h in (STAGE/DOCS[1]).read_text() for h in (*HASH,sha(BASE/RB)))
    assert all(name in (STAGE/DOCS[0]).read_text() for name in (V,B,CMD,APP,BACK,RV,RB))
    proof=STAGE/'离线测试记录'
    proof.mkdir(exist_ok=True)
    for n in tests:copy2(PROOF/(n+'.log'),proof)
    assert len(list(proof.iterdir()))==len(tests)
    (STAGE/SUM).write_text(''.join(f'{h}  {p}\n' for p,h in files(STAGE).items() if str(p)!=SUM))
    contents=files(STAGE)
    assert all(not str(p).endswith(('.key','.pem')) for p in contents)
    sums(STAGE)
    with TemporaryDirectory(dir=ROOT) as tmp:
        z=Path(tmp)/ZIP.name
        with ZipFile(z,'x',compression=ZIP_DEFLATED,compresslevel=9) as arc:
            for p in contents:arc.write(STAGE/p,str(Path(DEST.name)/p))
        with ZipFile(z) as arc:assert arc.testzip() is None and len(arc.namelist())==len(contents)
        unpack=Path(tmp)/'extracted'
        run('ditto','-x','-k',z,unpack)
        test=unpack/DEST.name
        assert files(test)==contents
        for p in contents:assert (test/p).stat().st_mode&0o111==(STAGE/p).stat().st_mode&0o111
        check(test,c)
        sums(test)
        h=sha(z)
        assert files(test)==files(STAGE)==contents and not DEST.exists() and not ZIP.exists()
        STAGE.rename(DEST)
        try:z.rename(ZIP)
        except OSError:
            DEST.rename(STAGE)
            raise
        assert sha(ZIP)==h and files(DEST)==contents
        print('PASS published',DEST,ZIP,h)
if __name__=='__main__':
    c=target()[1]
    bit_check(c)
    {'stage':stage,'publish':publish,'gate':lambda c:gate()}[sys.argv[1]](c)
