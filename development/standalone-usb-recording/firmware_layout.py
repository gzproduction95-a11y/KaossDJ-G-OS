"""Lay out the integrated prototype inside the stock application address range."""

from hashlib import sha256
from struct import pack, unpack_from

from capture_profile import APP_ADDRESS, capture_configuration
from check_recording import assemble

APP_END = 0x10000
STOCK_BODY_SHA = "fd612007dce99a59a34d02db09373ebe38bfd8c8db4acd84cde2bf1f71d0cd27"
TABLE_SOURCE = 0xe730
TABLE_RELOCATED = 0xe944
TABLE_COPY = 0x7988
TABLE_COPY_RESUME = 0x799e
TABLE_BYTES = 133 * 4
TABLE_END = TABLE_RELOCATED + TABLE_BYTES
DELTA = 0xe984
MASTER_RETURN_CODE = 0xe978
MASTER_RETURN_DELTA = 0xe986
BOOT_READY_TAIL = 0xbfbe
POST_BRIDGE_CALL = 0xc076
STOCK_POST_BRIDGE = 0x7b20
READ_PEER_READY = 0xcebe
READ_MODE = 0x79c2
STANDALONE_CONTROL_TAIL = 0x7366
SEND_INTERNAL_CONTROL = 0x5d66
USB_CODE = 0xea0c
USB_PROFILE = 0xeaf4
FLASH_CALLBACK = 0xff88
MASTER_GAIN_ARMED_CALLBACK = FLASH_CALLBACK + 2
CAPTURE_STEREO_SETUP = 0x8074
CAPTURE_SSI0_SELECTOR_OFFSET = 0x5c
RETURN_STATUS_REPLY = FLASH_CALLBACK + 0x64


def thumb_branch(source, destination, link=False):
    offset = destination - source - 4
    assert offset % 2 == 0 and -(1 << 24) <= offset < (1 << 24)
    sign = (offset >> 24) & 1
    j1 = 1 ^ sign ^ ((offset >> 23) & 1)
    j2 = 1 ^ sign ^ ((offset >> 22) & 1)
    return pack("<HH", 0xf000 | (sign << 10) | ((offset >> 12) & 0x3ff),
                (0xd000 if link else 0x9000) | (j1 << 13) | (j2 << 11) | ((offset >> 1) & 0x7ff))


def table_delta(firmware, *, compact_xor=False):
    original = TABLE_SOURCE - APP_ADDRESS
    relocated = TABLE_RELOCATED - APP_ADDRESS
    mask = bytearray(18)
    high_halves = bytearray()
    for index in range(TABLE_BYTES // 4):
        start = original + index * 4
        target = relocated + index * 4
        assert firmware[start:start + 2] == firmware[target:target + 2]
        if firmware[start + 2:start + 4] != firmware[target + 2:target + 4]:
            mask[index // 8] |= 1 << (index % 8)
            if compact_xor:
                before = unpack_from("<H", firmware, start + 2)[0]
                after = unpack_from("<H", firmware, target + 2)[0]
                difference = before ^ after
                assert difference < 0x80 or difference >= 0x8000
                high_halves.extend(bytes([difference]) if difference < 0x80 else pack(">H", difference))
            else:
                high_halves.extend(firmware[target + 2:target + 4])
    return bytes(mask + high_halves)


def build_application(firmware, *, master_return=False, capture_before_gain=False, capture_ssi0=False,
                      capture_48khz=False, late_master_return=False, ready_master_return=False,
                      observe_master_return=False, master_gain_bridge=False):
    assert sha256(firmware).hexdigest() == STOCK_BODY_SHA
    assert len(firmware) == APP_END - APP_ADDRESS
    if master_gain_bridge:
        assert master_return and capture_before_gain and capture_ssi0 and capture_48khz
        assert not (late_master_return or ready_master_return or observe_master_return)
    legacy_master_layout = master_return and not master_gain_bridge
    decoder_defines = ("MASTER_RETURN_LAYOUT",) if legacy_master_layout else ()
    delta_address = MASTER_RETURN_DELTA if legacy_master_layout else DELTA
    decoder_end = MASTER_RETURN_CODE if legacy_master_layout else delta_address
    if late_master_return or ready_master_return:
        assert capture_before_gain and capture_48khz and not (master_return or capture_ssi0)
        assert not (late_master_return and ready_master_return)
    compact = late_master_return or ready_master_return or master_gain_bridge
    if compact:
        decoder_defines = ("COMPACT_XOR_LAYOUT", f"COMPACT_DELTA_ADDRESS={delta_address:#x}")
    decoder = assemble("restore_control_table.S", decoder_defines)
    delta = table_delta(firmware, compact_xor=compact)
    startup_return = delta_address + len(delta) if master_gain_bridge else MASTER_RETURN_CODE
    gain_gate = startup_return + 14  # Length of the original B6 71 startup stub.
    assert not observe_master_return or ready_master_return
    usb_code = USB_CODE + (4 if observe_master_return else 0)
    usb_defines = (f"CAPTURE_PROFILE_ADDRESS={USB_PROFILE:#x}",)
    if capture_48khz:
        usb_defines += ("CAPTURE_48KHZ", f"USB_CODE_ADDRESS={usb_code:#x}")
    if observe_master_return:
        usb_defines += ("OBSERVE_RETURN", f"RETURN_STATUS_REPLY={RETURN_STATUS_REPLY:#x}")
    ep0 = assemble("integration_ep0.S", usb_defines)
    profile = capture_configuration(firmware, stock_alternate=2 if capture_48khz else 1)
    callback_defines = ("FIXED_CAPTURE_LEVEL",)
    if capture_before_gain:
        callback_defines += ("CAPTURE_BEFORE_GAIN",)
    if capture_ssi0:
        assert capture_before_gain, "The SSI0 diagnostic uses the pre-gain callback layout"
        selector_offset = 0x5a if master_gain_bridge else CAPTURE_SSI0_SELECTOR_OFFSET
        callback_defines += (f"CAPTURE_SSI0_SELECTOR_OFFSET={selector_offset:#x}",)
    if master_gain_bridge:
        gate_defines = (f"MASTER_GAIN_GATE={gain_gate:#x}", f"CALLBACK_ADDRESS={FLASH_CALLBACK:#x}")
        callback_defines += gate_defines
    if observe_master_return:
        callback_defines += ("OBSERVE_RETURN", f"CALLBACK_ADDRESS={FLASH_CALLBACK:#x}")
    callback = assemble(defines=callback_defines)

    slices = ((TABLE_RELOCATED, decoder_end, decoder), (delta_address, usb_code, delta),
              (usb_code, USB_PROFILE, ep0), (USB_PROFILE, TABLE_END, profile),
              (FLASH_CALLBACK, APP_END, callback))
    assert firmware[FLASH_CALLBACK - APP_ADDRESS:] == b"\xff" * (APP_END - FLASH_CALLBACK)
    image = bytearray(firmware)

    def write(address, data):
        offset = address - APP_ADDRESS
        assert 0 <= offset <= len(image) - len(data)
        image[offset:offset + len(data)] = data

    for start, end, contents in slices:
        assert start + len(contents) <= end, hex(start)
        write(start, contents)
    copy = pack("<H", 0x4640)  # Original destination r8 becomes argument r0.
    copy += thumb_branch(TABLE_COPY + 2, TABLE_RELOCATED, link=True)
    copy += thumb_branch(TABLE_COPY + 6, TABLE_COPY_RESUME)
    write(TABLE_COPY, copy)
    write(0x86bc, pack("<I", FLASH_CALLBACK | 1))
    if observe_master_return:
        config_offset, alternate_offset, dma_offset = (0x8c, 0xa2, 0x7c)
    else:
        config_offset, alternate_offset, dma_offset = (0x80, 0x9c, 0x68)
    for source, offset in ((0x8e36, 0), (0xabd4, config_offset), (0xaae6, alternate_offset)):
        write(source, thumb_branch(source, usb_code + offset))
    write(0x8ae0, thumb_branch(0x8ae0, usb_code + dma_offset, link=True))
    # Keep the native startup branch in the IPL entry page byte-identical.
    write(0xd778, thumb_branch(0xd778, usb_code + 0xc8))
    if capture_ssi0:
        offset = CAPTURE_STEREO_SETUP - APP_ADDRESS
        assert firmware[offset:offset + 6] == pack("<HHH", 0x1eff, 0x2202, 0x4669)
        selector = FLASH_CALLBACK + selector_offset
        write(CAPTURE_STEREO_SETUP,
              thumb_branch(CAPTURE_STEREO_SETUP, selector, link=True) + pack("<H", 0x2202))
    if master_return:
        stub = thumb_branch(startup_return, SEND_INTERNAL_CONTROL, link=True)
        stub += pack("<HH", 0x2071, 0x2100)  # movs r0, #0x71; movs r1, #0
        stub += thumb_branch(startup_return + len(stub), SEND_INTERNAL_CONTROL, link=True)
        stub += pack("<H", 0xbd08)  # Stock Standalone function epilogue: pop {r3, pc}.
        if master_gain_bridge:
            assert startup_return + len(stub) == gain_gate
            gate = assemble("master_gain_local.S", gate_defines)
            assert gain_gate + len(gate) <= usb_code
            write(gain_gate, gate)
        else:
            assert startup_return + len(stub) <= delta_address
        write(startup_return, stub)
        # Keep the native B6 5A message and append only the factory Audio Return selection.
        write(STANDALONE_CONTROL_TAIL, thumb_branch(STANDALONE_CONTROL_TAIL, startup_return))
    if late_master_return or ready_master_return:
        address = (delta_address + len(delta) + 3) & ~3
        if late_master_return:
            source = "late_master_return.S"
            calls = ((8, READ_MODE), (24, SEND_INTERNAL_CONTROL))
            hook = BOOT_READY_TAIL
            original = b"\x01\x20\x14\xe0"
        else:
            source = "ready_master_return.S"
            send_offset, post_bridge_offset = (0x20, 0x28) if observe_master_return else (0x22, 0x26)
            calls = ((0x10, READ_MODE), (0x16, READ_PEER_READY), (send_offset, SEND_INTERNAL_CONTROL),
                     (post_bridge_offset, STOCK_POST_BRIDGE))
            hook = POST_BRIDGE_CALL
            original = thumb_branch(hook, STOCK_POST_BRIDGE, link=True)
        code = bytearray(assemble(source, ("OBSERVE_RETURN",) if observe_master_return else ()))
        for offset, destination in calls:
            assert code[offset:offset + 4] == b"\xff\xf7\xff\xff"
            code[offset:offset + 4] = thumb_branch(address + offset, destination, link=True)
        assert address + len(code) <= usb_code
        assert firmware[hook - APP_ADDRESS:hook - APP_ADDRESS + 4] == original
        write(hook, thumb_branch(hook, address, link=ready_master_return))
        write(address, code)
    # The stock updater checks the 16-bit little-endian sum of the application.
    checksum = (-sum(unpack_from("<H", image, i)[0] for i in range(0, len(image), 2)
                     if i != 0x0e)) & 0xffff
    write(0x500e, pack("<H", checksum))
    return bytes(image)
