"""Package the documents and verify the files after extracting the release."""
from release import FINAL, HERE, VSB, BIN, EXPECTED, sha, GUI, verify, run, TemporaryDirectory, Path, copy2
from zipfile import ZipFile
import os

def manifest(root):
    return {p.relative_to(root):sha(p) for p in sorted(root.rglob('*')) if p.is_file() and p.name!='.DS_Store'}

def check(root):
    assert (sha(root/VSB),sha(root/BIN))==EXPECTED
    for folder in [root,root/'回退到T1']:
        app=folder/GUI
        run(['codesign','--verify','--strict',str(app)],check=True)
        assert any(os.access(p,os.X_OK) for p in (app/'Contents/MacOS').iterdir())
    verify(root)

def archive():
    dest=FINAL.with_name(FINAL.name+'.zip')
    assert __debug__ and not dest.exists()
    proof=FINAL/'离线测试记录'
    proof.mkdir(exist_ok=True)
    for name in ['先看这里.md','验证记录.md']:
        copy2(HERE/name,FINAL/name)
    for log in ['snap','fraction','mcu','beat','chain','replay','stress','install','package','final','six','extra','meter','drums','reopen','relay']:
        p=HERE/(log+'.log')
        if log!='package':assert all(d in p.read_text() for d in EXPECTED)
        copy2(p,proof/p.name)
    assert (HERE/'relay.log').read_text().count('PASS relay')==2
    assert 'PASS six reopen' in (HERE/'reopen.log').read_text()
    sums=FINAL/'SHA256SUMS.txt'
    sums.write_text(''.join(f'{h}  {name}\n' for name,h in manifest(FINAL).items() if name!=Path(sums.name)))
    with TemporaryDirectory(dir=HERE) as tmp:
        tmp=Path(tmp)
        z=tmp/dest.name
        from zipfile import ZIP_DEFLATED
        with ZipFile(z,'w',compression=ZIP_DEFLATED,compresslevel=9) as out:
            for name in manifest(FINAL):
                out.write(FINAL/name,str(Path(FINAL.name)/name))
        with ZipFile(z) as f:
            assert f.testzip() is None
            assert b'PASS all automatic' in f.read(FINAL.name+'/离线测试记录/snap.log')
            assert f.read(FINAL.name+'/'+BIN)==next((FINAL.parent/'DualDeck-T3').glob('*.bin')).read_bytes()
        run(['ditto','-x','-k',str(z),str(tmp/'unpacked')],check=True)
        root=tmp/'unpacked'/FINAL.name
        files=manifest(root)
        assert files==manifest(FINAL)
        check(root)
        z.rename(dest)
        print('PASS archive',len(files),'files',sha(dest),dest)
if __name__=='__main__':archive()
