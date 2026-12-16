"""Assemble the one-IPL-write prototype. Persistence is left to the caller."""
from hashlib import sha256
from pathlib import Path
from struct import iter_unpack, pack, pack_into
from subprocess import run
from tempfile import TemporaryDirectory
from zlib import crc32

from build_dual_diagnostic import BRIDGE, STORAGE_LOOP, STOCK, build_dual_diagnostic
from build_spi_diagnostic import SETUP_HOOK
from check_recording import HERE, assemble
from compact_panel_masks import START as MASKS
from firmware_layout import APP_ADDRESS, thumb_branch
from provision_flash_layout import reclaim
from recovery_resident_data import AUTOCAL_SECTORS, DUPLEX_SECTORS, MASTER_SECTORS, PROBE_SECTORS
from recovery_session import OUTSIDE_MASTER_SHA, outside_digest, verify_backup

GLUE = MASKS + 9*8*2 + 12  # packed masks and their index helper
STATE, BUFFER, REPLY = 0x20002b4c, 0x20003240, 0x20004240
SETUP, WORKER, CHECKS = 0x20002c00, 0x20002d60, 0x20004280


def compile_provisioning(*, autocal=False, probe=False, duplex=False):
    if autocal or probe or duplex:
        sectors=DUPLEX_SECTORS if duplex else PROBE_SECTORS if probe else AUTOCAL_SECTORS
        limit = f"PROVISION_LAST={len(sectors)-1}"
        worker_flags = (f"PROVISION_TABLE={CHECKS+8*len(sectors):#x}", limit)
        magic=0x5855444b if duplex else 0x3950444b if probe else 0x3850444b
        setup_flags = (limit, f"PROVISION_MAGIC={magic:#x}")
    else:
        worker_flags = setup_flags = ()
    with TemporaryDirectory(prefix="kaoss-provision-") as tmp:
        output = Path(tmp)/"worker.S"
        flags = ("RECOVERY_THREE","PROVISION_STREAM",f"RECOVERY_STATE={STATE:#x}",
                 f"RECOVERY_REFERENCE={BUFFER:#x}",f"PROVISION_CHECKS={CHECKS:#x}",*worker_flags)
        run(["clang","--target=armv7em-none-eabi","-mcpu=cortex-m4","-mthumb","-Oz",
             "-ffreestanding","-fno-builtin","-fno-jump-tables","-Wall","-Wextra","-Werror",
             *(f"-D{flag}" for flag in flags),"-S",str(HERE/"stock_sector_restore.c"),"-o",str(output)],check=True)
        worker = assemble(output)
    ep0 = assemble("provision_ep0.S",(f"PROVISION_STATE={STATE:#x}",f"PROVISION_REPLY={REPLY:#x}",
                   f"PROVISION_BUFFER={BUFFER:#x}",f"PROVISION_NEXT={BRIDGE+12|1:#x}",*setup_flags))
    assert SETUP+len(ep0) <= WORKER and WORKER+len(worker) <= BUFFER
    return ep0,worker


def build_provision_diagnostic(original, target, ipl, *, autocal=False, resident=None, service_screen=False,
                               probe=False, duplex=False, spare=()):
    verify_backup(original)
    assert not probe or autocal
    assert not duplex or probe
    assert len(target) == len(original)
    sectors = DUPLEX_SECTORS if duplex else PROBE_SECTORS if probe else AUTOCAL_SECTORS if autocal else MASTER_SECTORS
    if autocal:
        assert all(target[a:a+4096] == original[a:a+4096]
                   for a in range(0,len(original),4096) if a not in sectors)
    else:
        assert outside_digest(target,master=True)==OUTSIDE_MASTER_SHA
    setup_next = BRIDGE+12
    if resident is None:
        combined,stage,boot,code,_ = build_dual_diagnostic(provision_poll=GLUE+8)
    else:
        from firmware_layout import USB_CODE
        assert autocal
        combined,stage,boot,code,tail = resident
        setup_next = USB_CODE
    stock = STOCK.read_bytes()
    body,free = reclaim(combined,stock[256:],ipl)
    if resident is not None:
        free = (*free, *spare, tail)
    assert free[0][0] == GLUE
    ep0,worker = compile_provisioning(autocal=autocal,probe=probe,duplex=duplex)
    checks = b"".join(pack("<I",crc32(image[a:a+4096])) for a in sectors for image in (target,original))
    if autocal:
        checks += bytes(a >> 12 for a in sectors)
    parts = ((SETUP,ep0),(WORKER,worker),(CHECKS,checks))

    def write(at, data):
        body[at-APP_ADDRESS:at-APP_ADDRESS+len(data)] = data

    fields = {"PROVISION_STATE":STATE,"PROVISION_EP0":SETUP|1,"PROVISION_WORKER":WORKER|1,
              "DUAL_STORAGE":STORAGE_LOOP|1,"DUAL_SETUP":setup_next|1}
    extra = ("SERVICE_SCREEN",) if service_screen else ()
    prototype = assemble("provision_boot.S",tuple(f"{k}={v:#x}" for k,v in fields.items())+
                         ("PROVISION_DIRECTORY=0",)+extra)
    directory = GLUE+len(prototype)
    assert directory % 4 == 0
    fields["PROVISION_DIRECTORY"] = directory
    glue = assemble("provision_boot.S",tuple(f"{k}={v:#x}" for k,v in fields.items())+extra)
    assert len(glue) == len(prototype)
    directory_room = ((len(free)+3)*6+3)&~3
    apportion = [(directory+directory_room,free[0][1]),*free[1:]]
    table = bytearray()
    room = sum(end-start for start,end in apportion)
    for destination,data in parts:
        offset = 0
        while offset < len(data):
            assert apportion, (len(data)-offset,room,len(glue))
            start,end = apportion[0]
            count = min(end-start,len(data)-offset)
            write(start,data[offset:offset+count])
            table.extend(pack("<3H",start,destination+offset-0x20000000,count))
            offset += count
            if start+count==end:
                apportion.pop(0)
            else:
                apportion[0] = (start+count,end)
    assert len(table)+2 <= directory_room
    write(directory,table.ljust(directory_room,bytes(1)))
    write(GLUE,glue)

    at = SETUP_HOOK-APP_ADDRESS
    assert body[at:at+4] == thumb_branch(SETUP_HOOK,setup_next)
    write(SETUP_HOOK,thumb_branch(SETUP_HOOK,GLUE))
    before_usb = boot + code.index(bytes.fromhex("30bf")) - 6
    assert body[before_usb-APP_ADDRESS:before_usb-APP_ADDRESS+6] == bytes.fromhex("49f219339847")
    write(before_usb,thumb_branch(before_usb,GLUE+4))
    pack_into("<H",body,14,0)
    pack_into("<H",body,14,-sum(n for n, in iter_unpack("<H",body))&65535)
    assert body[0xc800-APP_ADDRESS:0xcc00-APP_ADDRESS] == stock[256+0xc800-APP_ADDRESS:256+0xcc00-APP_ADDRESS]
    assert len(body) == len(stock)-256
    return stock[:256]+body,stage,tuple(apportion)
