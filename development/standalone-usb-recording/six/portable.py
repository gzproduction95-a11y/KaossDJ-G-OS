"""Normalize the UTF-8 ZIP flag for extractors that default to CP437."""
from archive import *
from zipfile import ZIP_DEFLATED
from unicodedata import normalize
dest=FINAL.with_suffix('.zip')
original=HERE/'ditto-t3.zip'
assert not original.exists()
with TemporaryDirectory(dir=HERE) as temp:
 temp=Path(temp)
 z=temp/dest.name
 with ZipFile(z,'w',compression=ZIP_DEFLATED,compresslevel=9) as out:
    for path in sorted(FINAL.rglob('*')):
        assert not path.is_symlink()
        if path.name!='.DS_Store':out.write(path,normalize('NFC',str(path.relative_to(FINAL.parent))))
 with ZipFile(z) as f:
    assert f.testzip() is None
    assert f.read(FINAL.name+'/离线测试记录/relay.log').count(b'PASS relay')==2
    for line in (FINAL/'SHA256SUMS.txt').read_text().splitlines():
        digest,path=line.split('  ',1)
        from hashlib import sha256
        assert digest==sha(FINAL/path)==sha256(f.read(FINAL.name+'/'+path)).hexdigest()
 run(['ditto','-x','-k',str(z),str(temp/'unpacked')],check=True)
 root=temp/'unpacked'/FINAL.name
 assert manifest(root)==manifest(FINAL)
 check(root)
 copy2(dest,original)
 z.replace(dest)
 print('PASS portable ZIP, files',len(manifest(FINAL)),sha(dest),dest)
