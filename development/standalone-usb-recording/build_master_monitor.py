"""Rebuild R2 from known inputs before inserting the KDP8 R3 observer."""
from hashlib import sha256
from struct import pack, pack_into, iter_unpack
from build_master_combined import service_layout
from build_provision_diagnostic import GLUE, build_provision_diagnostic
from check_master_resident_startup import ROOT, STOCK, AUTO_DELAY, SUPERVISED_BASE, read_boot
from check_recording import assemble
from firmware_layout import APP_ADDRESS, USB_CODE
from master_mac import VSB_SHA, TARGET_SHA, TARGET, VSB, checked

OUT = ROOT/'固件交付/KDP8-R3'
NAME = 'KaossDJ_1.06_KDP8_R3_Monitor_48k_TEST.vsb'
START, LIMIT = 0xf1fc, 0xf2e0


def build():
    previous = ROOT/'固件交付/KDP8-R2'
    base = checked(previous/VSB,VSB_SHA)
    target = checked(previous/TARGET,TARGET_SHA)
    factory = (ROOT/'incoming/KAOSS-DJ_SPI_000000-0EFFFF_c22015.bin').read_bytes()
    ipl = read_boot(ROOT/'incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip')
    stock = STOCK.read_bytes()[256:]
    layout = service_layout(stock,ipl,GLUE+8)
    vsb,stage,free = build_provision_diagnostic(factory,target,ipl,autocal=True,resident=layout)
    if vsb != base or not any(lo<=START<LIMIT<=hi for lo,hi in free):
        raise ValueError('R2 base or reserved space mismatch')
    assert SUPERVISED_BASE+len(stage)==0x20004ff4 and USB_CODE==0xea0c
    assert target.count(stage)==1
    body=bytearray(vsb[256:])
    old=pack('<I',USB_CODE|1)
    at=GLUE-APP_ADDRESS
    assert body[at:at+136].count(old)==1
    pointer=body.index(old,at,at+136)
    code=assemble('master_monitor.S')
    if len(code)>LIMIT-START:
        raise ValueError('observer overflow')
    body[START-APP_ADDRESS:START-APP_ADDRESS+len(code)]=code
    pack_into('<I',body,pointer,START|1)
    pack_into('<H',body,14,0)
    pack_into('<H',body,14,-sum(v for v, in iter_unpack('<H',body))&65535)
    delta={i+APP_ADDRESS for i,(a,b) in enumerate(zip(base[256:],body)) if a!=b}
    assert delta <= {0x500e,0x500f,*range(START,LIMIT),*range(pointer+APP_ADDRESS,pointer+APP_ADDRESS+4)}
    assert not sum(v for v, in iter_unpack('<H',body))%65536
    assert body[0x7800:0x7c00]==stock[0x7800:0x7c00]
    print('Observer bytes',len(code),'setup literal',hex(pointer+APP_ADDRESS),'changed',len(delta))
    return base[:256]+body, target, stage, layout[2]


if __name__=='__main__':
    import sys
    data=build()[0]
    digest=sha256(data).hexdigest()
    print(digest)
    if sys.argv[1:]==['--export']:
        from master_mac import MONITOR_SHA
        if digest!=MONITOR_SHA:
            raise ValueError('unverified build')
        OUT.mkdir(exist_ok=True)
        with (OUT/NAME).open('xb') as out:
            out.write(data)
