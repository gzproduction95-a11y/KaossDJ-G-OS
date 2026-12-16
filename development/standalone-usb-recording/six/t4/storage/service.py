"""Link the expanded fixed-sector maintenance service and its signed host manifest.

No hardware operations. Only manifests for the exact supplied images are emitted.
The app's ordinary startup and audio stages do not use this maintenance arena.
"""
from pathlib import Path
from functools import lru_cache
from struct import pack,pack_into,unpack_from
from hashlib import sha256
from zlib import crc32
from importlib.util import spec_from_file_location, module_from_spec
from subprocess import run
from zipfile import ZipFile
from json import loads
from check_recording import assemble
from check_dsp_mix import DUMP
from inspect_spi_dump import factory_word_sum
from build_provision_diagnostic import SETUP,WORKER,STATE,BUFFER,REPLY,BRIDGE
from recovery_session import verify_backup
from .layout import OLD,BASE,ROOT,blackfin_boot_candidate,OLD_STREAM

HERE = Path(__file__).resolve().parent
UPDATER = ROOT/'modern-updater'
T33 = next(BASE.glob('*.vsb')).read_bytes()
assert sha256(T33).hexdigest()=='ee4467a9713c12d35621b1da618ed690c697cc9ef1f99cf61cf2acb9b8698985'
T1_DIR = BASE.parent/'DualDeck-T1'
T1_BIN = next(T1_DIR.glob('*.bin'))
T1 = T1_BIN.read_bytes()
T1_VSB = next(T1_DIR.glob('*.vsb')).read_bytes()
assert sha256(T1).hexdigest()=='37813635afb50cbf2371d936e7213ee5872216c496677d4ee986e5eeb967311e'
assert sha256(T1_VSB).hexdigest()=='052208ce98185f31c4098d4d2ca621060d9ce083b247352655a26c355edfb9be'
FACTORY = DUMP.read_bytes()
verify_backup(FACTORY)
DIRECTORY = 0xf59c
SLOTS = tuple(unpack_from('<3H',T33,DIRECTORY-0x5000+256+6*i) for i in range(17))
assert SLOTS[0]==(0xf608,0x2c00,336) and sum(n for _,_,n in SLOTS[1:])==1284
CHECKS = WORKER + 784
assert CHECKS == 0x20003070
# Stay inside the exact T3.3 maintenance worker SRAM span, even with added sectors.
LIMIT = (WORKER + 1176 - CHECKS)//9


def differences(source,target):
    assert len(source)==len(target)==len(FACTORY)
    return {a for a in range(0,len(source),4096) if source[a:a+4096]!=target[a:a+4096]}


def sectors(target,prior=OLD):
    # Include every source/factory difference so even interrupted installs
    # can be brought back to the archived image with this same service.
    for data in (target,prior):
        stream=blackfin_boot_candidate(data,0)
        assert stream and stream['entries']==OLD_STREAM['entries']
        assert stream['end_exclusive']==OLD_STREAM['end_exclusive']
        assert not factory_word_sum(data)
        assert data[:0x1000]==FACTORY[:0x1000]
    addresses=tuple(sorted(differences(FACTORY,target) | differences(FACTORY,prior)))
    assert 0 < len(addresses) <= LIMIT and addresses[0]>=0x1000 and addresses[-1]<len(FACTORY)
    return addresses


@lru_cache(None)
def kernel(count):
    assert 0<count<=LIMIT
    limit = f'PROVISION_LAST={count-1}'
    ep0 = assemble('provision_ep0.S',(f'PROVISION_STATE={STATE:#x}',f'PROVISION_REPLY={REPLY:#x}',
                   f'PROVISION_BUFFER={BUFFER:#x}',f'PROVISION_NEXT={BRIDGE+12|1:#x}',limit,'PROVISION_MAGIC=0x5855444b'))
    worker = assemble(HERE/'worker.S',(f'RECOVERY_STATE={STATE:#x}',f'RECOVERY_REFERENCE={BUFFER:#x}',
                     f'PROVISION_CHECKS={CHECKS:#x}',f'PROVISION_TABLE={CHECKS+count*8:#x}',limit))
    assert len(ep0)==336 and WORKER+len(worker)==CHECKS
    return ep0,worker


def _bytes(target,prior):
    addresses=sectors(target,prior)
    checks = b''.join(pack('<I',crc32(data[a:a+4096])) for a in addresses for data in (target,FACTORY))
    checks += bytes(a>>12 for a in addresses)
    ep0,worker=kernel(len(addresses))
    assert CHECKS+len(checks)<=BUFFER
    return ep0,worker+checks


def _ix(a):return a-0x5000+256


def verify(vsb,target,prior=OLD):
    assert vsb[:256]==T33[:256] and len(vsb)==len(T33)
    assert vsb[_ix(0xc800):_ix(0xcc00)]==T33[_ix(0xc800):_ix(0xcc00)]
    assert not factory_word_sum(vsb[256:])
    ep0,data=_bytes(target,prior)
    count=0
    for i,(source,_,room) in enumerate(SLOTS):
        src,dest,n=unpack_from('<3H',vsb,_ix(DIRECTORY)+i*6)
        if i==0:
            assert (src,dest,n)==SLOTS[0]
            expected=ep0
        elif count==len(data):
            assert (src,dest,n)==(0,0,0)
            continue
        else:
            assert src==source and dest==WORKER+count-0x20000000 and n==min(room,len(data)-count)
            expected=data[count:count+n]
            count+=n
        assert vsb[_ix(src):_ix(src)+n]==expected,(hex(src),n)
    assert count==len(data)
    assert not any(vsb[_ix(DIRECTORY)+6*len(SLOTS):_ix(0xf608)])


def patch(vsb,target,prior=OLD):
    if not __debug__:
        raise RuntimeError('Use normal Python with assertions enabled')
    assert len(vsb)==len(T33) and vsb[:256]==T33[:256]
    assert vsb[_ix(DIRECTORY):_ix(0xf608)]==T33[_ix(DIRECTORY):_ix(0xf608)]
    out=bytearray(vsb)
    ep0,data=_bytes(target,prior)
    offset=0
    for i,(src,_,room) in enumerate(SLOTS):
        if i==0:
            payload=ep0
            dest=SETUP
        else:
            payload=data[offset:offset+room]
            dest=WORKER+offset
            offset+=len(payload)
        fields=(src,dest-0x20000000,len(payload)) if payload else (0,0,0)
        pack_into('<3H',out,_ix(DIRECTORY)+6*i,*fields)
        if payload:
            pos=_ix(src)
            assert vsb[pos:pos+len(payload)]==T33[pos:pos+len(payload)],hex(src)
            out[pos:pos+len(payload)]=payload
    assert offset==len(data)
    pack_into('<H',out,270,0)
    pack_into('<H',out,270,-factory_word_sum(out[256:])&65535)
    result=bytes(out)
    verify(result,target,prior)
    return result


def package(vsb_path,bin_path,prior_bin_path):
    """Sign VSB and its paired external installer with the existing release tools.

    Reuse pack-dsp-release.py including the existing Swift signer. Only the copy
    of recovery_resident_data inside this helper carries the T4 sector tuple.
    """
    if not __debug__:
        raise RuntimeError('Do not disable manifest verification')
    v,b,p=map(Path,(vsb_path,bin_path,prior_bin_path))
    target,prior=b.read_bytes(),p.read_bytes()
    verify(v.read_bytes(),target,prior)
    addresses=sectors(target,prior)
    spec=spec_from_file_location('pack_t4_dsp',UPDATER/'pack-dsp-release.py')
    mod=module_from_spec(spec)
    spec.loader.exec_module(mod)

    extra='\n# Fixed, paired T4 maintenance sector profile.\nDUPLEX_SECTORS = '+repr(addresses)+'\n'
    class PairedArchive(ZipFile):
        def write(self,filename,arcname=None,*args,**kwargs):
            if arcname=='recovery_resident_data.py':
                self.writestr(arcname,Path(filename).read_bytes()+extra.encode())
            else:
                super().write(filename,arcname,*args,**kwargs)
    mod.DUPLEX_SECTORS=addresses
    mod.ZipFile=PairedArchive
    run(['sh',str(UPDATER/'sign-release.sh'),'paired-recording',sha256(v.read_bytes()).hexdigest(),str(v.resolve())],check=True)
    sources=[p,DUMP]
    if prior==OLD and target!=OLD:
        assert differences(FACTORY,T1).issubset(addresses)
        sources.append(T1_BIN)
    mod.package(v.resolve(),b.resolve(),DUMP,sources,probe=False,duplex=True)
    with ZipFile(v.with_name('.'+v.name+'.installer.pyz')) as z:
        assert z.testzip() is None and z.read('factory.spi')==FACTORY
        assert z.read('recovery_resident_data.py').endswith(extra.encode())
        assert loads(z.read('release-inputs.json'))=={
            'vsb':sha256(v.read_bytes()).hexdigest(),'bin':sha256(target).hexdigest(),'profile':'duplex',
            'from':[sha256(s.read_bytes()).hexdigest() for s in sources]}
