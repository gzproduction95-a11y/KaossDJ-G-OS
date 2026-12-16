"""Package only the binaries pinned after emulator verification. Never call the updater."""
from build import *
from shutil import copytree,copy2
from subprocess import run
from zipfile import ZipFile
import json
U=ROOT/'modern-updater'
FINAL=ROOT/'固件交付/DualDeck-T2'
GUI='KAOSS DJ 刷机工具.app'
OLDV=next(PRIOR.glob('*.vsb'))
OLDB=next(PRIOR.glob('*.bin'))
FACTORY=base.DUMP
BASELINE=('052208ce98185f31c4098d4d2ca621060d9ce083b247352655a26c355edfb9be','37813635afb50cbf2371d936e7213ee5872216c496677d4ee986e5eeb967311e')
EXPECTED=('c7e2897dd7f3b39929cd21f97b1a0c8f0357a6a95eae2446c4e18cad55f99d02','12a9293d3de02cd61ecd6f770372e5b2d925e5a2f5d0479bc21beb2c94992a49')
def sha(p):return sha256(p.read_bytes()).hexdigest()
def release(folder,v,b,source):
    copytree(PRIOR/GUI,folder/GUI,symlinks=True)
    run(['codesign','--verify','--strict',str(folder/GUI)],check=True)
    run(['sh',str(U/'sign-release.sh'),'paired-recording',sha(v),str(v)],check=True)
    run([sys.executable,'-B',str(U/'pack-dsp-release.py'),str(v),str(b),'--factory',str(FACTORY),
         '--from',str(source),'--from',str(FACTORY),'--duplex'],check=True)
    with ZipFile(folder/('.'+v.name+'.installer.pyz')) as z:
        assert z.testzip() is None and z.read('factory.spi')==FACTORY.read_bytes()
        assert json.loads(z.read('release-inputs.json'))=={'vsb':sha(v),'bin':sha(b),'profile':'duplex','from':[sha(source),sha(FACTORY)]}
def verify(folder):
    with TemporaryDirectory() as tmp:
        exe=Path(tmp)/'verify'
        run(['xcrun','swiftc','-parse-as-library','-module-cache-path',str(Path(tmp)/'modules'),
             *[str(U/'source'/name) for name in ['UpdateProtocol.swift','FirmwareFiles.swift','FlashPlan.swift','DSPInstall.swift']],
             str(HERE/'VerifyPair.swift'),'-o',str(exe)],check=True)
        run([str(exe),str(folder),str(folder/'回退到T1')],check=True)
def main():
    assert not FINAL.exists() and __debug__
    assert (sha(OLDV),sha(OLDB))==BASELINE
    vsb,bin_image,*_=build()
    assert (sha256(vsb).hexdigest(),sha256(bin_image).hexdigest())==EXPECTED
    for name,last in [('stress','PASS interleaved audio and MIDI'),('beat','PASS release, Hold'),('mcu','PASS Controller profile'),('install','PASS USb, one changed sector'),('chain','PASS both RCA'),('replay','PASS silent A')]:
        data=(HERE/(name+'.log')).read_text()
        assert all(d in data for d in EXPECTED) and last in data
    assert (HERE/'install.log').read_text().count('PASS USb, one changed sector')==2
    assert 'PASS USB clock' in (HERE/'beat.log').read_text()
    with TemporaryDirectory(dir=HERE) as tmp:
        folder=Path(tmp)/'DualDeck-T2'
        folder.mkdir()
        v,b=folder/VSB,folder/BIN
        v.write_bytes(vsb);b.write_bytes(bin_image)
        restore=folder/'回退到T1'
        restore.mkdir()
        copy2(OLDV,restore/OLDV.name)
        copy2(OLDB,restore/OLDB.name)
        copytree(PRIOR/'原厂恢复',folder/'原厂恢复')
        assert (folder/'原厂恢复/KaossDJ_v0106.vsb').read_bytes()==STOCK.read_bytes()
        release(folder,v,b,OLDB)
        release(restore,restore/OLDV.name,restore/OLDB.name,b)
        verify(folder)
        folder.rename(FINAL)
if __name__=='__main__':main()
