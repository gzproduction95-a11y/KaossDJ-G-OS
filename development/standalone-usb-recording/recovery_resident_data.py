"""Build fixed original-sector reference data for the simulated maintenance app."""
from ctypes import CDLL, c_char_p, c_int, c_void_p, create_string_buffer
from ctypes.util import find_library
from hashlib import sha256
from pathlib import Path
from struct import pack
from zlib import crc32

RESIDENT_SECTORS = (0x1c000,0x1f000,0x55000,0x6f000,0x70000)
REFERENCE_BANKS = ((0x5100,0x5f10),(0x6000,0x7020),(0x7800,0x8820),(0xf300,0xf510))
INSTALL_BANKS = (*REFERENCE_BANKS[:2],(0x7900,0x8820),REFERENCE_BANKS[-1])
EXTENT = 4096+32
BACKUP_SHA = "efc8c62bd4dec34561f5abf87ceaa9c6a5e722b646eb52692f507184c2ae0a45"
RESIDENT_SHA = "16c625396e51018d0723e2556523e11cfd47d77ee3803db97922908438023dd8"
MASTER_SECTORS = (*RESIDENT_SECTORS, 0x80000)
AUTOCAL_SECTORS = (0x12000, 0x13000, 0x1a000, *MASTER_SECTORS)
PROBE_SECTORS = (*AUTOCAL_SECTORS[:-1],0x7f000,AUTOCAL_SECTORS[-1])
DUPLEX_SECTORS = tuple(sorted((*PROBE_SECTORS, 0x74000, 0x78000)))
MASTER_INSTALL_BANKS = (*INSTALL_BANKS, (0xe620, 0xe9dc), (0xf660, 0xf6d0))
# Exact supervised offline fixture. The delay in these bytes is simulated.
MASTER_SHA = "25e0e8cbcbb41a96517077445ce0a3aa51629e6dfbce0067f9a2e0c63e225c54"


def compress_reference(image, *, install_from=None, master=False):
    installing = install_from is not None
    expected = (MASTER_SHA if master else RESIDENT_SHA) if installing else BACKUP_SHA
    if sha256(image).hexdigest() != expected:
        raise ValueError("未找到符合校验的固定维修镜像")
    if install_from is not None and sha256(install_from).hexdigest() != BACKUP_SHA:
        raise ValueError("未找到符合校验的原厂安装起点")
    library = find_library("lz4")
    if library is None:
        homebrew = Path("/opt/homebrew/lib/liblz4.dylib")
        if homebrew.is_file():
            library = str(homebrew)
        else:
            raise RuntimeError("liblz4 is needed to build the offline recovery reference")
    encode = CDLL(library).LZ4_compress_HC
    encode.argtypes = (c_char_p,c_void_p,c_int,c_int,c_int)
    encode.restype = c_int
    sectors = MASTER_SECTORS if master else RESIDENT_SECTORS
    factory_checks = tuple(crc32(install_from[a:a+4096]) for a in sectors) if installing else ()
    header_format = "<7H2x6I" if master else "<6H5I"
    header_size = (40 if master else 32) + 4*len(factory_checks)
    encoded, offsets, checks = bytearray(), [header_size], []
    for start in sectors:
        sample = image[start-16:start+4112]
        output = create_string_buffer(EXTENT+64)
        count = encode(sample,output,len(sample),len(output),12)
        assert count > 0
        encoded.extend(output.raw[:count])
        offsets.append(header_size+len(encoded))
        checks.append(crc32(sample))
    banks = (MASTER_INSTALL_BANKS if master else INSTALL_BANKS) if installing else REFERENCE_BANKS
    capacity = sum(end-start for start,end in banks)
    packed = pack(header_format,*offsets,*checks)+b"".join(pack("<I",n) for n in factory_checks)+encoded
    assert len(packed) <= capacity, (len(packed),capacity)
    return packed.ljust(capacity,b"\xff"),len(packed)
