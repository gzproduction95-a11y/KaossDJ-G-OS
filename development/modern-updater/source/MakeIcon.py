import struct,sys
from pathlib import Path
def chunk(name,payload):return name.encode()+struct.pack('>I',len(payload)+8)+payload
images=[('icp4',16),('icp5',32),('icp6',64),('ic07',128),('ic08',256),('ic09',512),('ic10',1024),('ic11',32),('ic12',64),('ic13',256),('ic14',512)]
def png(n):
    base=n if n in [16,32,128,256,512] else n//2
    path=Path(sys.argv[1])/('icon_%dx%d'%(base,base)+('@2x' if n!=base else '')+'.png')
    data=path.read_bytes()
    assert struct.unpack('>II',data[16:24])==(n,n)
    return data
Path(sys.argv[2]).write_bytes(chunk('icns',b''.join(chunk(key,png(n)) for key,n in images)))
