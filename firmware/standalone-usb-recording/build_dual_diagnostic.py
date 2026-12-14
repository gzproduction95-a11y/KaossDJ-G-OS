"""Link a common KDJ6/live diagnostic application and a checked SPI stage in memory."""
from hashlib import sha256
from struct import iter_unpack, pack_into
from zlib import crc32

from build_spi_diagnostic import CONFIG_HOOK, EARLY_KEYS_HOOK, SETUP_HOOK, STANDALONE_HOOKS, USB_CONFIG
from build_universal_diagnostic import STOCK, build
from check_master_stage_loader import STAGE_SECTOR, add_stage
from check_mcu_snapshot_layout import END, UART_CALL
from check_recording import assemble
from firmware_layout import APP_ADDRESS, thumb_branch
from mcu_snapshot import compiled_snapshot

KDJ6_SHA = "7c3a1e6baef47ca25c3fab5163778372b4a260c1c2cd11b3ce006ce25a70c3f0"
KDJ6_SETUP, KDJ6_CONFIG, KDJ6_PROFILE = 0xef18, 0xffc4, 0xffe0
BRIDGE = 0xefec
MODE_GETTER, UART_POLL_CALL = 0xd778, 0xb998
C_INIT_CALL, C_INIT = 0xdf0a, 0xd944
STATE, SELECT, STAGE = 0x20004a00, 0x4b4c4956, 0x20004a20
READY = STATE + 8
VALIDATED = STATE + 16
STORAGE_LOOP = BRIDGE + 24
CONTEXT, SCRATCH, MAILBOX, REPLY = 0x20005000, 0x200050e0, 0x20005120, 0x200051a0


def linked_stage():
    stage = bytearray()

    def add(data):
        address = STAGE + len(stage)
        stage.extend(data)
        stage.extend(bytes(-len(stage) % 4))
        return address

    flags = (f"TRACE_CONTEXT={CONTEXT:#x}", f"TRACE_MAILBOX={MAILBOX:#x}")
    trace = add(assemble("trace_mailbox_ep0.S", (*flags,f"TRACE_SCRATCH={REPLY:#x}",
                                                f"TRACE_NEXT={KDJ6_SETUP|1:#x}")))
    uart = add(assemble("trace_uart_resident.S",flags))
    options = dict(next_setup=trace,context=CONTEXT,scratch=SCRATCH,original=0x8100,
                   deferred=True,trace_mailbox=MAILBOX,dual_receive=True)
    provisional, _ = compiled_snapshot(**options)
    entry = STAGE + len(stage)
    observer = (entry + len(provisional) + 3) & ~3
    ep0, audio = compiled_snapshot(observer=observer,**options)
    assert add(ep0) == entry and add(audio) == observer
    poll = add(assemble("mcu_snapshot_poll.S",(f"SNAPSHOT_CONTEXT={CONTEXT:#x}",
                        f"SNAPSHOT_ENTRY={observer:#x}",f"TRACE_MAILBOX={MAILBOX:#x}")))
    assert STAGE+len(stage) <= CONTEXT
    return bytes(stage), entry, uart, poll


def build_dual_diagnostic(*, provision_poll=None):
    """Keep old KDJ6 intact on disk. The live path requires a verified NOR stage."""
    vsb, boot, code = build()
    assert sha256(vsb).hexdigest() == KDJ6_SHA
    factory = STOCK.read_bytes()[256:]
    app = bytearray(vsb[256:])
    stage, setup, uart, poll = linked_stage()

    def original(address, length):
        offset = address-APP_ADDRESS
        return app[offset:offset+length]

    def write(address, data):
        offset = address-APP_ADDRESS
        app[offset:offset+len(data)] = data

    assert original(KDJ6_PROFILE,len(USB_CONFIG)) == USB_CONFIG
    assert original(SETUP_HOOK,4) == thumb_branch(SETUP_HOOK,KDJ6_SETUP)
    assert original(CONFIG_HOOK,4) == thumb_branch(CONFIG_HOOK,KDJ6_CONFIG)
    fields = {"LIVE_STATE": STATE, "LIVE_READY": READY, "LIVE_SELECT": SELECT, "LIVE_CONTEXT": CONTEXT,
              "LIVE_SETUP": setup|1, "LIVE_UART": uart|1, "LIVE_POLL": poll|1,
              "KDJ6_KEYS": STANDALONE_HOOKS|1, "KDJ6_PROFILE": KDJ6_PROFILE,
              "KDJ6_CONFIG": KDJ6_CONFIG|1, "KDJ6_SETUP": KDJ6_SETUP|1}
    if provision_poll is not None:
        fields["PROVISION_POLL"] = provision_poll | 1
    bridge = assemble("dual_diagnostic_boot.S",tuple(f"{k}={v:#x}" for k,v in fields.items())+("LIVE_LOADER=1",))
    loader_address = (BRIDGE+len(bridge)+3)&~3
    fields["LIVE_LOADER"] = loader_address|1
    linked = assemble("dual_diagnostic_boot.S",tuple(f"{k}={v:#x}" for k,v in fields.items()))
    assert len(linked) == len(bridge)
    params = {"SOURCE": STAGE_SECTOR, "BASE": STAGE, "LENGTH": len(stage),
              "CRC": crc32(stage), "READY": VALIDATED}
    loader = assemble("master_stage_loader.S",("MASTER_STAGE_SINGLE_READ", *(
        f"MASTER_STAGE_{k}={v:#x}" for k,v in params.items())))
    finish = loader_address+len(loader)
    assert finish <= END
    assert original(BRIDGE,END-BRIDGE) == factory[BRIDGE-APP_ADDRESS:END-APP_ADDRESS]
    write(BRIDGE,linked)
    write(loader_address,loader)
    wait = boot + code.index(bytes.fromhex("30bf"))
    assert original(wait,4) == bytes.fromhex("30bffde7")
    write(wait,thumb_branch(wait,STORAGE_LOOP))
    assert original(C_INIT_CALL,4) == thumb_branch(C_INIT_CALL,C_INIT,link=True)
    write(C_INIT_CALL,thumb_branch(C_INIT_CALL,BRIDGE+28,link=True))
    patches = (
        (EARLY_KEYS_HOOK,thumb_branch(EARLY_KEYS_HOOK,STANDALONE_HOOKS),False),
        (MODE_GETTER,bytes.fromhex("10480068"),False),
        (CONFIG_HOOK,thumb_branch(CONFIG_HOOK,KDJ6_CONFIG),False),
        (SETUP_HOOK,thumb_branch(SETUP_HOOK,KDJ6_SETUP),False),
        (UART_CALL,thumb_branch(UART_CALL,0xb6b8,link=True),True),
        (UART_POLL_CALL,thumb_branch(UART_POLL_CALL,0xb97e,link=True),True),
    )
    for offset,(at,expected,link) in enumerate(patches):
        assert original(at,4) == expected
        write(at,thumb_branch(at,BRIDGE+4*offset,link=link))
    entry = 0xc800-APP_ADDRESS
    assert app[entry:entry+1024] == factory[entry:entry+1024]
    pack_into("<H",app,14,0)
    pack_into("<H",app,14,-sum(n for n, in iter_unpack("<H",app)) & 0xffff)
    return bytes(app), stage, boot, code, END-finish


def with_live_stage(dsp_image, stage):
    """Stage only in the archived unused sector, with the DSP boot records retained."""
    return add_stage(dsp_image, stage)
