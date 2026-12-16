"""Only publish a byte-for-byte qualified archive. Never replace older releases."""
from package_t4 import *

SUMS='SHA256SUMS.txt'
DEST=FINAL.with_name(FINAL.name+'.zip')
DOCS=['先看这里.md','验证记录.md']
EXTRA={'package':'PASS stage','final':'PASS suite final','reopen':'PASS suite reopen',
       'legacy':'PASS legacy T3.3 kick+cymbal and fractional beats, 8 DSP to panel cases'}
LOGS=CHECKS|EXTRA

def manifest(folder):
    return {p.relative_to(folder):filehash(p) for p in sorted(folder.rglob('*'))
            if p.is_file() and p.name!='.DS_Store'}

def checksum(folder):
    r=subprocess.run(['shasum','-a','256','-c',SUMS],cwd=folder,check=True,capture_output=True,text=True)
    assert len(r.stdout.splitlines())==len(manifest(folder))-1
    print('PASS shasum',len(r.stdout.splitlines()),'entries')

def qualify(folder):
    v,b,back=gate()
    for key,marker in EXTRA.items():require(key,marker)
    assert 'PASS 12 sessions' in require('final','skipped SOF 5')
    assert 'PASS six reopen x8' in require('reopen','PASS session 7')
    assert require('package','wrong BIN rejection').count('PASS GUI pair')==2
    assert (folder/VSB).read_bytes()==v and (folder/BIN).read_bytes()==b
    assert next((folder/RETURN).glob('*.vsb')).read_bytes()==back
    for p in (folder,folder/RETURN):
        vsb,=p.glob('*.vsb')
        binfile,=p.glob('*.bin')
        for suffix in ['installer.pyz','dsp.json','release.json']:
            assert (p/('.'+vsb.name+'.'+suffix)).is_file()
        assert manifest(p/GUI)==manifest(BASE/GUI)
    assert (folder/CMD).read_bytes()==(HERE/'read.command').read_bytes()
    with ZipFile(folder/READER) as archive:
        assert archive.testzip() is None
        assert archive.read('__main__.py')==(HERE/'t4_reader.py').read_bytes()
        assert archive.read('read_spi_diagnostic.py')==(HERE.parents[1]/'read_spi_diagnostic.py').read_bytes()
    for sha in (*EXPECTED,BACK,digest(layout.OLD)):assert sha in (HERE/DOCS[1]).read_text()
    assert all(x in (HERE/DOCS[0]).read_text() for x in [GUI,VSB,BIN,CMD,RETURN])
    print('PASS pin, pair, readers, updater, documents and',len(LOGS),'logs')

def publish():
    if not __debug__:raise RuntimeError('Enable assertions')
    assert not FINAL.exists() and not DEST.exists()
    qualify(STAGE)
    proof=STAGE/'离线测试记录'
    proof.mkdir(exist_ok=True)
    for name in LOGS:copy2(LOG/(name+'.log'),proof)
    assert len(list(proof.glob('*.log')))==len(LOGS)==20
    for name in DOCS:copy2(HERE/name,STAGE)
    lines=''.join(f'{digest}  {name}\n' for name,digest in manifest(STAGE).items() if str(name)!=SUMS)
    (STAGE/SUMS).write_text(lines)
    files=manifest(STAGE)
    checksum(STAGE)
    with TemporaryDirectory(dir=HERE) as work:
        work=Path(work)
        z=work/DEST.name
        with ZipFile(z,'x',compression=ZIP_DEFLATED,compresslevel=9) as archive:
            for name in files:archive.write(STAGE/name,str(Path(FINAL.name)/name))
        with ZipFile(z) as archive:
            assert archive.testzip() is None and len(archive.namelist())==len(files)
        run('ditto','-x','-k',z,work/'unpacked')
        root=work/'unpacked'/FINAL.name
        assert manifest(root)==files
        for p in files:assert (root/p).stat().st_mode&0o111==(STAGE/p).stat().st_mode&0o111
        checksum(root)
        check(root)
        assert files==manifest(root)==manifest(STAGE)
        h=filehash(z)
        print('PASS extracted archive and executable modes',len(files),h)
        assert not FINAL.exists() and not DEST.exists()
        STAGE.rename(FINAL)
        try:
            z.rename(DEST)
        except OSError:
            FINAL.rename(STAGE)
            raise
        assert filehash(DEST)==h and manifest(FINAL)==files
        print('PASS published',FINAL,DEST,h)
if __name__=='__main__':publish()
