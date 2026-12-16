"""Stage only the exact emulator-qualified pair. No USB access."""
from integrated import *
from tempfile import TemporaryDirectory
from shutil import copytree,copy2
import os,subprocess,json
from zipfile import ZipFile,ZIP_DEFLATED

EXPECTED=('b655faf9a2a353c039a0d94f0231e17c3715f85b08be09b5085b8fa34ddc773b','f964698aad7a014b5a16a449fef7ff8763dd8d974009eb6b0b4c5fd01b113648')
BACK='c27d0de523dcbfae5fd36799f8d7426dda32c3230da0b96608f6b5737f374f6d'
BASE=layout.BASE
STAGE=HERE/'staging'/'DualDeck-T4'
FINAL=BASE.parent/STAGE.name
LOG=HERE/'logs'
GUI='KAOSS DJ 刷机工具.app'
BIN='DualDeck_T4_DSP.bin'
VSB='KaossDJ_1.06_DualDeck_T4.vsb'
RETURN='回退到T3.3'
CMD='读取T4状态.command'
READER='T4诊断.pyz'
CHECKS={'ui':'PASS 52 + Mode','snap':'PASS all automatic','probe':'PASS native UART into ARM',
        'fx':'PASS T4 52 → 75 software qualification','btt':'PASS T4 BTT full offline regression',
        'reader':'PASS host reader','install':'QUALIFIED '+' '.join([*EXPECTED,BACK]),
        'overlap':'PASS BTT first result','read':'PASS native ARM USB control'}
for name in ['mcu','beat','chain','stress','replay','extra','six']:
    CHECKS[name]='PASS suite '+name
def digest(b):return sha256(b).hexdigest()
def filehash(p):return digest(p.read_bytes())
def require(name,marker):
    text=(LOG/(name+'.log')).read_text()
    assert all(k in text for k in (*EXPECTED,marker)),(name,marker)
    assert 'Traceback' not in text and 'AssertionError' not in text
    return text

def gate():
    if not __debug__:raise RuntimeError('Run normally with assertions enabled.')
    v,b,*_=build6()
    assert (digest(v),digest(b))==EXPECTED
    for name,marker in CHECKS.items():require(name,marker)
    assert require('install','PASS T1 upgrade').count('PASS SPI interruption')==2
    assert require('six','PASS suite six').count('PASS USB and SSI and isolation mask')==4
    assert 'cases 18' in require('fx','cases 8')
    assert require('probe','410 blocks identical')
    back=service.patch(service.T33,layout.OLD,prior=b)
    assert digest(back)==BACK
    return v,b,back

def run(*args):subprocess.run(list(map(str,args)),check=True)
def check(folder):
    assert (filehash(folder/VSB),filehash(folder/BIN))==EXPECTED
    restore=folder/RETURN
    assert filehash(next(restore.glob('*.vsb')))==BACK
    assert next(restore.glob('*.bin')).read_bytes()==layout.OLD
    assert (folder/'原厂恢复/KaossDJ_v0106.vsb').read_bytes()==base.STOCK.read_bytes()
    for item in (folder,restore):
        run('codesign','--verify','--strict',item/GUI)
        assert any(os.access(x,os.X_OK) for x in (item/GUI/'Contents/MacOS').iterdir())
        vsb=next(item.glob('*.vsb'))
        helper=item/('.'+vsb.name+'.installer.pyz')
        with ZipFile(helper) as z:
            assert z.testzip() is None
            cfg=json.loads(z.read('release-inputs.json'))
            assert cfg['vsb']==filehash(vsb) and cfg['bin']==filehash(next(item.glob('*.bin')))
            assert z.read('factory.spi')==service.FACTORY
    assert os.access(folder/CMD,os.X_OK)
    run('/bin/bash','-n',folder/CMD)
    run('/usr/bin/python3','-IB',folder/READER,'--self-test')
    with TemporaryDirectory() as tmp:
        exe=Path(tmp)/'verify'
        run('xcrun','swiftc','-parse-as-library','-module-cache-path',Path(tmp)/'modules',
             *[service.UPDATER/'source'/name for name in ['UpdateProtocol.swift','FirmwareFiles.swift','FlashPlan.swift','DSPInstall.swift']],
             HERE.parents[1]/'beat/VerifyPair.swift', '-o',exe)
        run(exe,folder,restore)
    print('PASS T4 and rollback signed manifests, old GUI verification, reader')
def stage():
    assert not STAGE.exists() and not FINAL.exists()
    for name,src in [('overlap','btt/overlap.log'),('read','storage/read.log')]:
        copy2(HERE/src,LOG/(name+'.log'))
    v,b,back=gate()
    STAGE.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=STAGE.parent) as work:
        folder=Path(work)/STAGE.name
        rollback=folder/RETURN
        rollback.mkdir(parents=True)
        for out in (folder,rollback):copytree(BASE/GUI,out/GUI,symlinks=True)
        copytree(BASE/'原厂恢复',folder/'原厂恢复')
        (folder/VSB).write_bytes(v)
        (folder/BIN).write_bytes(b)
        rb_v=rollback/'KaossDJ_1.06_T3_3_Return.vsb'
        rb_b=rollback/'DualDeck_T3_3_DSP.bin'
        rb_v.write_bytes(back)
        rb_b.write_bytes(layout.OLD)
        service.package(folder/VSB,folder/BIN,rb_b)
        service.package(rb_v,rb_b,folder/BIN)
        copy2(ROOT/'离线研究/BTT短时复核/BF527/LICENSE.BTT',folder/'BTT-LICENSE.txt')
        with ZipFile(folder/READER,'x',compression=ZIP_DEFLATED) as reader:
            reader.write(HERE/'t4_reader.py','__main__.py')
            reader.write(HERE.parents[1]/'read_spi_diagnostic.py','read_spi_diagnostic.py')
        copy2(HERE/'read.command',folder/CMD)
        (folder/CMD).chmod(0o755)
        check(folder)
        folder.rename(STAGE)
    print('PASS stage',STAGE)
if __name__=='__main__':stage()
