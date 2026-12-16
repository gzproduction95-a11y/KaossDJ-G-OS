"""Dry-run the external helper packaging, excluding private-key operations.

Loads only the local test bundle in an isolated Python process. The script
never calls install(), ProvisionConnection or a USB backend.
"""
from storage import service as s
from unittest.mock import patch
from tempfile import TemporaryDirectory
from subprocess import run
from pathlib import Path
from json import dumps


def check(v,b):
    for app,goal,prior,bases in ((v,b,s.OLD,(s.OLD,s.FACTORY,s.T1)),
                      (s.patch(s.T33,s.OLD,b),s.OLD,b,(b,s.FACTORY))):
        with TemporaryDirectory() as folder:
            p=Path(folder)
            vp,bp,pp=p/'dummy.vsb',p/'dummy.bin',p/'prior.bin'
            vp.write_bytes(app)
            bp.write_bytes(goal)
            pp.write_bytes(prior)
            with patch('subprocess.run') as compiler,patch.object(s,'run') as sign:
                s.package(vp,bp,pp)
                assert compiler.call_count==2 and sign.call_count==1
            helper=next(p.glob('*.pyz'))
            expected=[s.sha256(data).hexdigest() for data in bases]
            code="""import sys,json,zipfile,runpy
from pathlib import Path
helper=sys.argv[1]
sys.path.insert(0,helper)
import provision_session,offline_spi_nor,recovery_resident_data
with zipfile.ZipFile(helper) as archive:
 config=json.loads(archive.read('release-inputs.json'))
 assert config['from']==json.loads(sys.argv[3])
 assert archive.testzip() is None
 profile=tuple(json.loads(sys.argv[2]))
 assert profile==provision_session.DUPLEX_SECTORS==offline_spi_nor.DUPLEX_SECTORS
 assert profile==recovery_resident_data.DUPLEX_SECTORS
 module=runpy.run_path(helper,run_name='drycheck')
 assert module['sector_options']('duplex')==(profile,{'duplex': True})
 module['verified_file'](Path(sys.argv[4]),45312,config['vsb'])
 module['verified_file'](Path(sys.argv[5]),983040,config['bin'])
 try:module['verified_file'](Path(sys.argv[6]),983040,config['bin'])
 except ValueError:pass
 else:raise AssertionError('Wrong BIN accepted')
print('PASS unsigned dry run, isolated helper profile and wrong BIN rejection',len(profile),config['from'])
"""
            run(['/usr/bin/python3','-IBc',code,str(helper),dumps(s.sectors(goal,prior)),dumps(expected),str(vp),str(bp),str(pp)],check=True)
if __name__=='__main__':
    from integrated import build6
    v,b,*_=build6()
    check(v,b)
