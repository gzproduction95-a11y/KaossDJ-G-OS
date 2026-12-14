"""Exercise the exact Standalone Master image and its six-sector recovery offline."""
from argparse import ArgumentParser
from hashlib import sha256
from json import loads
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from build_spi_diagnostic import diagnostic_layout
from check_dsp_master_block_gate import resident_image
from check_dsp_mix import DUMP
from check_dsp_trace_observer import assemble as assemble_dsp
from check_ep0 import request
from check_integrated import test_update_entry
from check_master_resident_startup import ROOT, STOCK, SUPERVISED_TEST_DELAY, read_boot, test as check_resident_startup
from check_recording import assemble
from check_readback_ipl_receiver import END, IPL_PAGE, PACKET, PAGE, START, boot_choice, replay
from check_recovery_profile import (GUARD, INSTALL_GUARD, INSTALL_PUMP, RESIDENT_EP0, RESIDENT_PUMP, STATE, WORKER,
                                    build_profile, check_boot_routing, check_cold_entry)
from check_stock_sector_restore import DONE, FAILED, compile_worker, connect_service, submitted, worker_job
from check_three_sector_recovery import mutation_plan
from offline_spi_nor import ERASE, PROGRAM, OfflineSectorNOR, SimulatedPowerLoss
from recovery_resident_data import BACKUP_SHA, MASTER_INSTALL_BANKS, MASTER_SECTORS, MASTER_SHA
from recovery_session import OUTSIDE_MASTER_SHA, install_resident, outside_digest, recover_original

SECTOR_BYTES = 4096
START_INSTALL, START_RESTORE = 0xe5, 0xe4
NOT_FACTORY = 12
PREFLIGHT_VSB = ROOT / "固件交付/只读预检-存储与IPL/KaossDJ_1.06_KDJ5_Boot_Preflight_TEST.vsb"
PREFLIGHT_VSB_SHA = "2d9f37678944631dd1d8b5d3643ee9eeaf359b00f0c12e979baaf5c392d6592c"


def build_profiles(vsb, target):
    stock = vsb[256:]
    _, (service_entry, _), *_ = diagnostic_layout(stock, standalone=True, registers=True, early_keys=True)
    defines = ("RECOVERY_THREE", f"RECOVERY_STATE={STATE:#x}", f"RECOVERY_WORKER={WORKER:#x}")
    profiles = []
    for installing in (True, False):
        flags = (*defines, "RESIDENT_INSTALL") if installing else defines
        pump = assemble("recovery_foreground.S", flags)
        worker = compile_worker(resident=True, resident_install=installing, master=True)
        profile = build_profile(worker, pump, resident=True, master=True,
                                resident_target=target if installing else None)
        guard = INSTALL_GUARD if installing else GUARD
        spans = ((0x5100, 0x5f10), (0xf300, 0xf510), (RESIDENT_EP0, 0xf660))
        if installing:
            spans += ((0x7800, INSTALL_PUMP), MASTER_INSTALL_BANKS[2], *MASTER_INSTALL_BANKS[4:])
        else:
            spans += ((0x7800, 0x8820),)
        check_cold_entry(profile, extra_reference_spans=spans)
        check_boot_routing(stock, profile, service_entry, extra_reference_spans=spans, guard_address=guard)
        test_update_entry(stock, profile)
        profiles.append((profile, pump))
    return profiles


def transfer(vsb, profile, current, expected, new_chip, *, installing, full_host):
    image, pump = profile
    chip = new_chip(current)
    address, size = (INSTALL_PUMP, 36) if installing else (RESIDENT_PUMP, 28)
    start, other = (START_INSTALL, START_RESTORE) if installing else (START_RESTORE, START_INSTALL)
    usb, step, delays, _ = connect_service(vsb, image, pump, chip, state_bytes=size, pump_address=address)
    capability = pack("<4s8I", b"KDI6" if installing else b"KDR6", 1, 0x70000, SECTOR_BYTES,
                      *MASTER_SECTORS[:4], MASTER_SECTORS[-1])
    assert usb(request(0xc0, 0xd7, length=len(capability))) == capability
    assert usb(request(0xc0, 0xd7, length=32)) is None
    for opcode in (other, 0xe2, 0xe3):
        assert usb(request(0x40, opcode)) is None
    assert usb(request(0x40, start, 1)) is None
    assert step() == (0, 0, 0, 0)
    if full_host:
        starts = 0

        def control(*fields):
            nonlocal starts
            setup = request(*fields)
            reply = usb(setup)
            if setup == request(0x40, start):
                starts += 1
                assert reply == b""
                raise TimeoutError("modeled lost START acknowledgement")
            return reply

        def progress(pass_number, count, total):
            if count == total:
                print(f"USB archive read {pass_number}: {total} bytes", flush=True)

        polling = dict(master=True, wait=step, progress=progress, clock=lambda: len(delays)/1000)
        if installing:
            assert install_resident(control, current, expected, **polling) == "verified_installed"
        else:
            assert recover_original(control, expected, **polling) == "verified_original"
        assert starts == 1
    else:
        assert usb(request(0x40, start)) == b"" and not submitted(chip)
        for _ in range(850):
            state = step()
            if state[1] in (DONE, FAILED):
                break
        assert state == (0, DONE, 0, 0), state
    assert chip.data == expected
    assert submitted(chip) == mutation_plan(current, expected, MASTER_SECTORS)
    return bytes(chip.data)


def check_cuts(install, restore, original, target, new_chip, *, all_cuts):
    for profile, initial, expected in ((install, original, target), (restore, target, original)):
        plan = mutation_plan(initial, expected, MASTER_SECTORS)
        boundaries = set()
        for sector in MASTER_SECTORS:
            writes = [(i, packet[0]) for i, packet in enumerate(plan, 1)
                      if int.from_bytes(packet[1:4], "big") // SECTOR_BYTES * SECTOR_BYTES == sector]
            assert writes and writes[0][1] == ERASE
            boundaries.update(i for i, opcode in writes if opcode == ERASE)
            if writes[-1][1] == PROGRAM:
                boundaries.add(writes[-1][0])
        positions = range(1, len(plan)+1) if all_cuts else sorted(boundaries)
        for position in positions:
            interrupted = new_chip(initial, cut_at=position)
            with TestCase().assertRaises(SimulatedPowerLoss):
                worker_job(profile, interrupted).finish()
            assert submitted(interrupted) == plan[:position]
            assert outside_digest(interrupted.data, master=True) == OUTSIDE_MASTER_SHA
            retry = new_chip(interrupted.data)
            assert worker_job(install, retry).finish() == (FAILED, NOT_FACTORY) and not submitted(retry)
            rescued = new_chip(interrupted.data)
            assert worker_job(restore, rescued).finish() == (DONE, 0)
            assert submitted(rescued) == mutation_plan(interrupted.data, original, MASTER_SECTORS)
            assert rescued.data == original
        print(f"Recovered original from {len(positions)} of {len(plan)} possible modeled cuts "
              f"during {'installation' if profile is install else 'recovery'}.", flush=True)


def check_ipl_transitions(boot, preflight, install, candidate, restore, stock):
    entry_page = slice(IPL_PAGE-START, IPL_PAGE-START+PAGE)
    transitions = ((preflight, install), (install, candidate), (candidate, restore),
                   (install, restore), (restore, stock))
    for current, target in transitions:
        assert current[entry_page] == target[entry_page] == stock[entry_page]
        packets = [(address, target[address-START:address-START+PACKET])
                   for address in range(START, END, PACKET)]
        state, image, writes = replay(boot, current, packets)
        assert state == "complete" and image == target
        assert all(address != IPL_PAGE for _, address, _ in writes)
        assert boot_choice(boot, image) == "application"
        assert boot_choice(boot, image, force_ipl=True) == "IPL"
        for event in (writes[0], writes[len(writes)//2], writes[-2]):
            kind, address, _ = event
            state, torn, _ = replay(boot, current, packets, cut=(kind, address))
            assert state == "cut" and boot_choice(boot, torn) == "IPL"
            state, repaired, writes_after_cut = replay(boot, torn, packets)
            assert state == "complete" and repaired == target
            assert all(address != IPL_PAGE for _, address, _ in writes_after_cut)
    print(f"Read-back IPL replayed {len(transitions)} application transitions and resumed after "
          f"{len(transitions)*3} modeled interruptions. The entry page was never written.", flush=True)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--assembler", required=True)
    parser.add_argument("--objcopy", required=True)
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--all-cuts", action="store_true")
    scope.add_argument("--ipl-only", action="store_true")
    scope.add_argument("--full-host", action="store_true",
                       help="also read the entire archive twice before and after both USB transfers")
    args = parser.parse_args()
    original = DUMP.read_bytes()
    assert sha256(original).hexdigest() == BACKUP_SHA
    archive = ROOT / "incoming/KAOSS-DJ_KDJ5_2026-12-13_preflight.zip"
    with ZipFile(archive) as preflight:
        flash = loads(preflight.read("preflight.json"))["external_flash"]
    assert flash["known_geometry"] and int(flash["status"], 16) == 0
    identity, sfdp = bytes.fromhex(flash["jedec_id"]), bytes.fromhex(flash["sfdp"])

    def new_chip(data, **kwargs):
        return OfflineSectorNOR(data, identity=identity, sfdp=sfdp, master=True, **kwargs)

    with TemporaryDirectory(prefix="kaoss-master-install-") as tmp:
        def asm(text):
            return assemble_dsp(text, args.assembler, args.objcopy, Path(tmp))

        dsp_flash, _ = resident_image(original, asm, rearm=True)
        app, target = check_resident_startup(archive, dsp_flash, delay=SUPERVISED_TEST_DELAY)
    assert sha256(target).hexdigest() == MASTER_SHA
    changed = tuple(i for i in range(0, len(original), SECTOR_BYTES)
                    if original[i:i+SECTOR_BYTES] != target[i:i+SECTOR_BYTES])
    assert changed == MASTER_SECTORS, changed
    print("Recording application SHA-256", sha256(app).hexdigest(), flush=True)
    vsb = STOCK.read_bytes()
    install, restore = build_profiles(vsb, target)
    preflight_vsb = PREFLIGHT_VSB.read_bytes()
    assert sha256(preflight_vsb).hexdigest() == PREFLIGHT_VSB_SHA
    check_ipl_transitions(read_boot(archive), preflight_vsb[256:], install[0], app, restore[0], vsb[256:])
    if args.ipl_only:
        return
    installed = transfer(vsb, install, original, target, new_chip, installing=True, full_host=args.full_host)
    restored = transfer(vsb, restore, installed, original, new_chip, installing=False, full_host=args.full_host)
    assert sha256(restored).hexdigest() == BACKUP_SHA
    for profile, image in ((install[0], installed), (restore[0], restored)):
        chip = new_chip(image)
        assert worker_job(profile, chip).finish() == (DONE, 0) and not submitted(chip)
    print("Native USB and worker installed and restored the exact image; repeats wrote nothing.", flush=True)
    check_cuts(install[0], restore[0], original, target, new_chip, all_cuts=args.all_cuts)


if __name__ == "__main__":
    main()
